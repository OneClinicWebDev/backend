from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from core.models import Cliente

from .erros import RegraGestaoError
from .models_estoque import Produto
from .models_financeiro import Cobranca, Despesa, FechamentoMes, FormaPagamento, Pagamento
from .servicos_estoque import registrar_entrada
from .servicos_financeiro import (
    cancelar_cobranca,
    criar_cobranca,
    criar_despesa,
    estornar_pagamento,
    pagar_despesa,
    registrar_pagamento,
    saldo_credito,
)
from .servicos_vendas import cancelar_venda, criar_venda
from .tests_base import BaseGestao


class CobrancaTest(BaseGestao):
    def cobranca(self, valor="100.00", parcelas=1):
        return criar_cobranca(self.clinica, self.u_admin, Decimal(valor), Cobranca.AVULSA, "Teste de cobrança", cliente=self.cliente, parcelas=parcelas)

    def test_padroes_criados_para_clinica_nova(self):
        self.assertTrue(self.pix.pk)
        self.assertTrue(self.conta.pk)

    def test_pagamento_parcial_e_total(self):
        c = self.cobranca()
        registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("40"))
        c.refresh_from_db()
        self.assertEqual(c.status, Cobranca.PARCIAL)
        registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("60"))
        c.refresh_from_db()
        self.assertEqual(c.status, Cobranca.PAGA)

    def test_pagamento_maior_que_saldo_recusado(self):
        c = self.cobranca()
        with self.assertRaises(RegraGestaoError):
            registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("101"))

    def test_data_futura_recusada(self):
        c = self.cobranca()
        with self.assertRaises(RegraGestaoError):
            registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("10"), timezone.localdate() + timedelta(days=1))

    def test_cartao_parcelas_acima_do_limite(self):
        c = self.cobranca()
        with self.assertRaises(RegraGestaoError):
            registrar_pagamento(c, self.u_admin, self.credito, self.conta, Decimal("10"), parcelas_cartao=13)

    def test_pix_nao_aceita_parcelas(self):
        c = self.cobranca()
        with self.assertRaises(RegraGestaoError):
            registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("10"), parcelas_cartao=2)

    def test_taxa_congelada_no_pagamento(self):
        self.credito.taxa_percentual = Decimal("5")
        self.credito.save()
        c = self.cobranca()
        p = registrar_pagamento(c, self.u_admin, self.credito, self.conta, Decimal("100"), parcelas_cartao=2)
        self.credito.taxa_percentual = Decimal("1")
        self.credito.save()
        p.refresh_from_db()
        self.assertEqual(p.valor_taxa, Decimal("5.00"))
        self.assertEqual(p.valor_liquido, Decimal("95.00"))

    def test_estorno_reabre_cobranca(self):
        c = self.cobranca()
        p = registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("100"))
        with self.assertRaises(RegraGestaoError):
            estornar_pagamento(p, self.u_admin, "x")
        estornar_pagamento(p, self.u_admin, "Pagamento lançado errado")
        c.refresh_from_db()
        self.assertEqual(c.status, Cobranca.ABERTA)
        p.refresh_from_db()
        self.assertEqual(p.status, Pagamento.ESTORNADO)

    def test_cancelar_com_pagamento_exige_destino(self):
        c = self.cobranca()
        registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("100"))
        with self.assertRaises(RegraGestaoError):
            cancelar_cobranca(c, self.u_admin, "Cliente desistiu")

    def test_cancelar_gerando_credito_e_usar_credito(self):
        c = self.cobranca()
        registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("100"))
        cancelar_cobranca(c, self.u_admin, "Cliente desistiu", destino=Cobranca.DESTINO_CREDITO, valor_credito=Decimal("80"))
        self.assertEqual(saldo_credito(self.cliente), Decimal("80.00"))
        forma = FormaPagamento.objects.get(clinica=self.clinica, tipo="CREDITO_CLIENTE")
        c2 = self.cobranca("50.00")
        registrar_pagamento(c2, self.u_admin, forma, self.conta, Decimal("50"))
        self.assertEqual(saldo_credito(self.cliente), Decimal("30.00"))
        with self.assertRaises(RegraGestaoError):
            registrar_pagamento(self.cobranca("100.00"), self.u_admin, forma, self.conta, Decimal("100"))

    def test_parcelas_somam_o_total(self):
        c = self.cobranca("100.00", 3)
        self.assertEqual(sum(p.valor for p in c.parcelas.all()), Decimal("100.00"))
        self.assertEqual(c.parcelas.count(), 3)

    def test_valor_maximo(self):
        with self.assertRaises(RegraGestaoError):
            self.cobranca("500000.01")

    def test_mes_fechado_bloqueia_pagamento(self):
        c = self.cobranca()
        antigo = timezone.localdate().replace(day=1) - timedelta(days=5)
        FechamentoMes.objects.create(clinica=self.clinica, ano=antigo.year, mes=antigo.month, fechado_por=self.u_admin)
        with self.assertRaises(RegraGestaoError):
            registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("10"), antigo)


class DespesaTest(BaseGestao):
    def test_despesa_recorrente_gera_proxima(self):
        d = criar_despesa(self.clinica, self.u_admin, {"descricao": "Aluguel", "valor": Decimal("1000"), "vencimento": timezone.localdate(), "recorrencia": Despesa.MENSAL})
        pagar_despesa(d, self.u_admin, self.conta, self.pix)
        d.refresh_from_db()
        self.assertEqual(d.status, Despesa.PAGA)
        self.assertEqual(Despesa.objects.filter(clinica=self.clinica, status=Despesa.ABERTA).count(), 1)

    def test_descricao_curta_recusada(self):
        with self.assertRaises(RegraGestaoError):
            criar_despesa(self.clinica, self.u_admin, {"descricao": "ab", "valor": Decimal("10"), "vencimento": timezone.localdate()})


class VendaTest(BaseGestao):
    def setUp(self):
        super().setUp()
        self.p = self.produto("Creme", preco="50.00")
        registrar_entrada(self.p, self.u_admin, Decimal("10"), Decimal("20"))

    def vender(self, papel="ADMIN", usuario=None, qtd="2", **extra):
        return criar_venda(self.clinica, usuario or self.u_admin, papel, [{"produto": self.p, "quantidade": Decimal(qtd)}], cliente=self.cliente, **extra)

    def test_venda_baixa_estoque_e_gera_cobranca(self):
        v = self.vender()
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("8"))
        self.assertEqual(v.total, Decimal("100.00"))
        self.assertEqual(v.cobranca.status, Cobranca.ABERTA)

    def test_venda_com_pagamento_imediato(self):
        v = self.vender(pagamentos=[{"forma": self.pix, "conta": self.conta, "valor": Decimal("100")}])
        v.cobranca.refresh_from_db()
        self.assertEqual(v.cobranca.status, Cobranca.PAGA)

    def test_sem_estoque_nao_vende(self):
        with self.assertRaises(RegraGestaoError):
            self.vender(qtd="11")
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("10"))

    def test_produto_so_de_uso_nao_vende(self):
        uso = self.produto("Luvas", tipo=Produto.USO)
        registrar_entrada(uso, self.u_admin, Decimal("5"), Decimal("1"))
        with self.assertRaises(RegraGestaoError):
            criar_venda(self.clinica, self.u_admin, "ADMIN", [{"produto": uso, "quantidade": Decimal("1")}])

    def test_secretaria_nao_da_desconto_acima_de_10(self):
        with self.assertRaises(RegraGestaoError):
            self.vender("SECRETARIO", self.u_sec, desconto_total=Decimal("20"))
        self.assertIsNotNone(self.vender("SECRETARIO", self.u_sec, desconto_total=Decimal("10")))

    def test_venda_duplicada_em_sequencia_e_barrada(self):
        self.vender()
        with self.assertRaises(RegraGestaoError):
            self.vender()

    def test_cancelar_venda_devolve_estoque_e_estorna(self):
        v = self.vender(pagamentos=[{"forma": self.pix, "conta": self.conta, "valor": Decimal("100")}])
        cancelar_venda(v, self.u_admin, "Cliente devolveu")
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("10"))
        v.refresh_from_db()
        self.assertTrue(v.cancelada)
        self.assertFalse(Pagamento.objects.filter(cobranca=v.cobranca, status=Pagamento.CONFIRMADO).exists())
        with self.assertRaises(RegraGestaoError):
            cancelar_venda(v, self.u_admin, "De novo")

    def test_api_secretaria_vende_mas_nao_cancela(self):
        corpo = {"cliente": self.cliente.pk, "itens": [{"produto": self.p.pk, "quantidade": "1"}]}
        r = self.api(self.u_sec).post("/api/estoque/vendas/", corpo, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r2 = self.api(self.u_sec).post(f"/api/estoque/vendas/{r.json()['id']}/cancelar/", {"motivo": "Teste"}, format="json")
        self.assertEqual(r2.status_code, 403)

    def test_api_venda_parcelada(self):
        corpo = {"cliente": str(self.cliente.pk), "itens": [{"produto": self.p.pk, "quantidade": "2"}], "parcelas": 4}
        r = self.api(self.u_admin).post("/api/estoque/vendas/", corpo, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        cob = Cobranca.objects.get(venda__pk=r.json()["id"])
        self.assertEqual(cob.parcelas.count(), 4)
        r2 = self.api(self.u_admin).post("/api/estoque/vendas/", {**corpo, "parcelas": 30}, format="json")
        self.assertEqual(r2.status_code, 400)

    def test_api_erro_de_regra_vira_400_amigavel(self):
        corpo = {"itens": [{"produto": self.p.pk, "quantidade": "999"}]}
        r = self.api(self.u_admin).post("/api/estoque/vendas/", corpo, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("detail", r.json())


class FinanceiroApiTest(BaseGestao):
    def test_permissoes(self):
        self.assertEqual(self.api(self.u_sec).get("/api/financeiro/resumo/").status_code, 403)
        self.assertEqual(self.api(self.u_admin).get("/api/financeiro/resumo/").status_code, 200)
        self.assertEqual(self.api(self.u_sec).get("/api/financeiro/caixa-dia/").status_code, 200)
        self.assertEqual(self.api(self.u_prof).get("/api/financeiro/caixa-dia/").status_code, 403)
        self.assertEqual(self.api(self.u_sec).get("/api/financeiro/despesas/").status_code, 403)
        self.assertEqual(self.api(self.u_sec).get("/api/financeiro/formas-pagamento/").status_code, 200)
        self.assertEqual(self.api(self.u_prof).get("/api/alertas/").status_code, 200)

    def test_sem_header_de_clinica(self):
        c = self.api(self.u_admin)
        c.defaults.pop("HTTP_X_CLINICA_ID")
        self.assertEqual(c.get("/api/financeiro/resumo/").status_code, 403)

    def test_cobranca_avulsa_e_pagamento_pela_api(self):
        a = self.api(self.u_sec)
        r = a.post("/api/financeiro/cobrancas/", {"cliente": self.cliente.pk, "descricao": "Avaliação", "valor": "150.00", "parcelas": 2}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = a.post(f"/api/financeiro/cobrancas/{r.json()['id']}/pagar/", {"forma": self.pix.pk, "conta": self.conta.pk, "valor": "75.00"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "PARCIAL")

    def test_estorno_so_admin(self):
        c = criar_cobranca(self.clinica, self.u_admin, Decimal("50"), Cobranca.AVULSA, "Teste de cobrança", cliente=self.cliente)
        p = registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("50"))
        r = self.api(self.u_sec).post(f"/api/financeiro/pagamentos/{p.pk}/estornar/", {"motivo": "Erro de lançamento"}, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.api(self.u_admin).post(f"/api/financeiro/pagamentos/{p.pk}/estornar/", {"motivo": "Erro de lançamento"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_resumo_calcula_resultado(self):
        c = criar_cobranca(self.clinica, self.u_admin, Decimal("200"), Cobranca.AVULSA, "Teste de cobrança", cliente=self.cliente)
        registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("200"))
        d = criar_despesa(self.clinica, self.u_admin, {"descricao": "Material", "valor": Decimal("50"), "vencimento": timezone.localdate()})
        pagar_despesa(d, self.u_admin, self.conta, self.pix)
        r = self.api(self.u_admin).get("/api/financeiro/resumo/").json()
        self.assertEqual(Decimal(str(r["receita_bruta"])), Decimal("200"))
        self.assertEqual(Decimal(str(r["resultado"])), Decimal("150"))

    def test_fechar_mes_corrente_recusado(self):
        h = timezone.localdate()
        r = self.api(self.u_admin).post("/api/financeiro/fechamentos/fechar/", {"ano": h.year, "mes": h.month}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_forma_credito_so_credito_parcela(self):
        r = self.api(self.u_admin).post("/api/financeiro/formas-pagamento/", {"nome": "Pix 2x", "tipo": "PIX", "taxa_percentual": "0", "max_parcelas": 2}, format="json")
        self.assertEqual(r.status_code, 400)


class FaturamentoAtendimentosTest(BaseGestao):
    def test_resumo_traz_atendimentos_realizados_do_periodo(self):
        from core.models import ProcedimentoRealizado
        from core.servicos_atendimento import concluir_atendimento

        ag = self.agendamento()
        concluir_atendimento(ag.pk, self.u_admin)
        r = self.api(self.u_admin).get("/api/financeiro/resumo/").json()
        self.assertEqual(r["atendimentos"]["quantidade"], 1)
        self.assertEqual(Decimal(str(r["atendimentos"]["total"])), ProcedimentoRealizado.objects.get().valor)
        self.assertEqual(r["atendimentos"]["por_profissional"][0]["quantidade"], 1)


class ExtratoTest(BaseGestao):
    def setUp(self):
        super().setUp()
        c = criar_cobranca(self.clinica, self.u_admin, Decimal("200"), Cobranca.AVULSA, "Avaliação inicial", cliente=self.cliente)
        registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("120"))
        d = criar_despesa(self.clinica, self.u_admin, {"descricao": "Material de limpeza", "valor": Decimal("40"), "vencimento": timezone.localdate()})
        pagar_despesa(d, self.u_admin, self.conta, self.pix)

    def baixar(self, usuario, rota, **params):
        return self.api(usuario).get(f"/api/financeiro/extratos/{rota}/", params)

    def test_clinica_nos_tres_formatos(self):
        r = self.baixar(self.u_admin, "clinica", formato="pdf")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        r = self.baixar(self.u_admin, "clinica", formato="png")
        self.assertTrue(r.content.startswith(b"\x89PNG"))
        r = self.baixar(self.u_admin, "clinica", formato="txt")
        texto = r.content.decode("utf-8")
        self.assertIn("EXTRATO FINANCEIRO DA CLÍNICA", texto)
        self.assertIn("R$ 120,00", texto)
        self.assertIn("Material de limpeza", texto)

    def test_cliente_so_mostra_dados_dele(self):
        outro = Cliente.objects.create(usuario=self.novo_usuario("52998224725", "Outro Cliente"), clinica=self.clinica, telefone="47988888888")
        c2 = criar_cobranca(self.clinica, self.u_admin, Decimal("999"), Cobranca.AVULSA, "Cobrança de outro", cliente=outro)
        r = self.baixar(self.u_sec, "cliente", cliente=self.cliente.pk, formato="txt")
        texto = r.content.decode("utf-8")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Avaliação inicial", texto)
        self.assertNotIn("Cobrança de outro", texto)
        self.assertNotIn("Material de limpeza", texto)
        self.assertTrue(c2.pk)

    def test_permissoes_e_validacoes(self):
        self.assertEqual(self.baixar(self.u_sec, "clinica").status_code, 403)
        self.assertEqual(self.baixar(self.u_prof, "cliente", cliente=self.cliente.pk).status_code, 403)
        self.assertEqual(self.baixar(self.u_admin, "clinica", formato="exe").status_code, 400)
        self.assertEqual(self.baixar(self.u_admin, "clinica", de="2020-01-01", ate="2026-12-01").status_code, 400)
        self.assertEqual(self.baixar(self.u_admin, "clinica", de="2026-12-10", ate="2026-12-01").status_code, 400)
        self.assertEqual(self.baixar(self.u_admin, "cliente").status_code, 400)
        import uuid
        self.assertEqual(self.baixar(self.u_admin, "cliente", cliente=str(uuid.uuid4())).status_code, 400)
        self.assertEqual(self.baixar(self.u_admin, "cliente", cliente="abc").status_code, 400)

    def test_cliente_de_outra_clinica_e_recusado(self):
        from core.models import Clinica

        outra = Clinica.objects.create(cnpj="45723174000110", razao_social="Outra LTDA", nome_fantasia="Outra", telefone="47977777777")
        estranho = Cliente.objects.create(usuario=self.novo_usuario("16899535009", "Cliente Alheio"), clinica=outra, telefone="47966666666")
        self.assertEqual(self.baixar(self.u_admin, "cliente", cliente=estranho.pk).status_code, 400)

    def test_geracao_e_auditada(self):
        from core.models import Auditoria

        self.baixar(self.u_admin, "clinica", formato="txt")
        self.assertTrue(Auditoria.objects.filter(entidade="Extrato", clinica=self.clinica).exists())

    def test_limite_de_requisicoes(self):
        codigos = [self.baixar(self.u_admin, "clinica", formato="txt").status_code for _ in range(12)]
        self.assertIn(429, codigos)


class NomesDeClienteTest(BaseGestao):
    def test_listas_trazem_o_nome_do_cliente(self):
        c = criar_cobranca(self.clinica, self.u_admin, Decimal("80"), Cobranca.AVULSA, "Consulta de retorno", cliente=self.cliente)
        registrar_pagamento(c, self.u_admin, self.pix, self.conta, Decimal("80"))
        api = self.api(self.u_admin)
        self.assertEqual(api.get("/api/financeiro/cobrancas/").json()["results"][0]["cliente_nome"], "Cliente Teste")
        self.assertEqual(api.get("/api/financeiro/pagamentos/").json()["results"][0]["cliente_nome"], "Cliente Teste")
        self.assertEqual(len(api.get("/api/financeiro/cobrancas/", {"busca": "Cliente Teste"}).json()["results"]), 1)
        self.assertEqual(len(api.get("/api/financeiro/cobrancas/", {"cliente": str(self.cliente.pk)}).json()["results"]), 1)
        self.assertEqual(api.get("/api/financeiro/cobrancas/", {"cliente": "xx"}).status_code, 400)
