from decimal import Decimal

from core.models import Pacote, ProcedimentoRealizado
from core.servicos_atendimento import concluir_atendimento, estornar_procedimento

from .models_estoque import ConsumoAtendimento, KitConsumo, KitItem, Produto
from .models_financeiro import Cobranca
from .servicos_estoque import registrar_entrada
from .tests_base import BaseGestao


class AtendimentoKitTest(BaseGestao):
    def setUp(self):
        super().setUp()
        self.p = self.produto("Máscara", tipo=Produto.USO)
        registrar_entrada(self.p, self.u_admin, Decimal("10"), Decimal("3"))
        self.kit = KitConsumo.objects.create(clinica=self.clinica, servico=self.servico)
        KitItem.objects.create(kit=self.kit, produto=self.p, quantidade=Decimal("2"))

    def test_concluir_baixa_kit_e_estorno_devolve(self):
        ag = self.agendamento()
        concluir_atendimento(ag.pk, self.u_admin)
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("8"))
        consumo = ConsumoAtendimento.objects.get()
        self.assertEqual(consumo.status, ConsumoAtendimento.APLICADO)
        estornar_procedimento(ag, self.u_admin, "Lançado por engano")
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("10"))
        consumo.refresh_from_db()
        self.assertEqual(consumo.status, ConsumoAtendimento.DEVOLVIDO)

    def test_falta_de_estoque_nao_bloqueia_atendimento(self):
        KitItem.objects.filter(kit=self.kit).update(quantidade=Decimal("50"))
        ag = self.agendamento()
        concluir_atendimento(ag.pk, self.u_admin)
        self.assertTrue(ProcedimentoRealizado.objects.filter(agendamento=ag).exists())
        self.assertEqual(ConsumoAtendimento.objects.get().status, ConsumoAtendimento.PENDENTE)

    def test_ajuste_do_profissional_so_no_proprio_atendimento(self):
        ag = self.agendamento()
        concluir_atendimento(ag.pk, self.u_admin)
        consumo = ConsumoAtendimento.objects.get()
        corpo = {"itens": [{"produto": self.p.pk, "quantidade": "3"}], "motivo": "Usei mais"}
        r = self.api(self.u_prof).post(f"/api/estoque/consumos/{consumo.pk}/ajustar/", corpo, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("7"))

    def test_desvio_grande_exige_motivo(self):
        ag = self.agendamento()
        concluir_atendimento(ag.pk, self.u_admin)
        consumo = ConsumoAtendimento.objects.get()
        corpo = {"itens": [{"produto": self.p.pk, "quantidade": "6"}]}
        r = self.api(self.u_admin).post(f"/api/estoque/consumos/{consumo.pk}/ajustar/", corpo, format="json")
        self.assertEqual(r.status_code, 400)


class ConsumoPorAgendamentoTest(BaseGestao):
    def setUp(self):
        super().setUp()
        self.p = self.produto("Máscara", tipo=Produto.USO)
        registrar_entrada(self.p, self.u_admin, Decimal("10"), Decimal("3"))

    def url(self, ag):
        return f"/api/estoque/consumos/por-agendamento/?agendamento={ag.pk}"

    def test_sem_conclusao_nao_ha_consumo(self):
        ag = self.agendamento()
        r = self.api(self.u_prof).get(self.url(ag))
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()["procedimento"])

    def test_lista_kits_e_profissional_aplica_no_proprio_atendimento(self):
        kit = KitConsumo.objects.create(clinica=self.clinica, servico=self.servico)
        KitItem.objects.create(kit=kit, produto=self.p, quantidade=Decimal("2"))
        ag = self.agendamento()
        KitConsumo.objects.filter(pk=kit.pk).update(ativo=False)
        concluir_atendimento(ag.pk, self.u_admin)
        ConsumoAtendimento.objects.all().delete()
        KitConsumo.objects.filter(pk=kit.pk).update(ativo=True)
        d = self.api(self.u_prof).get(self.url(ag)).json()
        self.assertIsNone(d["consumo"])
        self.assertEqual(len(d["kits"]), 1)
        self.assertTrue(d["kits"][0]["sugerido"])
        corpo = {"kit": kit.pk, "procedimento": d["procedimento"]}
        r = self.api(self.u_prof).post("/api/estoque/consumos/aplicar-kit/", corpo, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("8"))
        d2 = self.api(self.u_prof).get(self.url(ag)).json()
        self.assertIsNotNone(d2["consumo"])
        self.assertEqual(d2["kits"], [])
        r2 = self.api(self.u_prof).post("/api/estoque/consumos/aplicar-kit/", corpo, format="json")
        self.assertEqual(r2.status_code, 400)

    def test_profissional_nao_ve_atendimento_de_outro(self):
        from core.models import Colaborador, Role

        ag = self.agendamento()
        concluir_atendimento(ag.pk, self.u_admin)
        outro_u = self.novo_usuario("16899535009", "Outra Profissional")
        Colaborador.objects.create(usuario=outro_u, clinica=self.clinica, role=Role.objects.get(nome=Role.PROFISSIONAL))
        r = self.api(outro_u).get(self.url(ag))
        self.assertEqual(r.status_code, 400)
        self.assertIn("seus próprios", r.json()["detail"])

    def test_parametro_invalido(self):
        r = self.api(self.u_prof).get("/api/estoque/consumos/por-agendamento/?agendamento=abc")
        self.assertEqual(r.status_code, 400)


class PacoteCobrancaTest(BaseGestao):
    def criar_pacote(self):
        return Pacote.objects.create(
            clinica=self.clinica, cliente=self.cliente, servico=self.servico,
            quantidade_sessoes=3, valor_total=Decimal("300.00"),
        )

    def test_pacote_novo_gera_cobranca(self):
        pacote = self.criar_pacote()
        c = Cobranca.objects.get(origem_tipo=Cobranca.PACOTE, origem_id=str(pacote.pk))
        self.assertEqual(c.valor_total, Decimal("300.00"))

    def test_pacote_com_valor_em_texto_gera_cobranca(self):
        pacote = Pacote.objects.create(
            clinica=self.clinica, cliente=self.cliente, servico=self.servico,
            quantidade_sessoes=2, valor_total="150.00",
        )
        self.assertTrue(Cobranca.objects.filter(origem_tipo=Cobranca.PACOTE, origem_id=str(pacote.pk)).exists())

    def test_cancelar_pacote_sem_pagamento_cancela_cobranca(self):
        pacote = self.criar_pacote()
        pacote.status = Pacote.CANCELADO
        pacote.save()
        c = Cobranca.objects.get(origem_tipo=Cobranca.PACOTE, origem_id=str(pacote.pk))
        self.assertEqual(c.status, Cobranca.CANCELADA)

    def test_cancelar_pacote_pago_e_barrado(self):
        from django.core.exceptions import ValidationError
        from .servicos_financeiro import registrar_pagamento

        pacote = self.criar_pacote()
        c = Cobranca.objects.get(origem_tipo=Cobranca.PACOTE, origem_id=str(pacote.pk))
        registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("100"))
        pacote.status = Pacote.CANCELADO
        with self.assertRaises(ValidationError):
            pacote.save()
