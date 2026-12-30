from decimal import Decimal

from core.models import ProcedimentoRealizado
from core.servicos_atendimento import concluir_atendimento

from .erros import RegraGestaoError
from .models_financeiro import Cobranca, Fatura, Pagamento
from .servicos_estoque import registrar_entrada
from .servicos_faturas import criar_fatura
from .servicos_financeiro import cancelar_cobranca
from .servicos_vendas import cancelar_venda
from .tests_base import BaseGestao


class FaturaTest(BaseGestao):
    def setUp(self):
        super().setUp()
        self.p = self.produto("Creme", preco="50.00")
        registrar_entrada(self.p, self.u_admin, Decimal("10"), Decimal("20"))
        ag = self.agendamento()
        concluir_atendimento(ag.pk, self.u_admin)
        self.proc = ProcedimentoRealizado.objects.get()

    def partes(self, qtd="2", parcelas_produto=3, pagar_proc=True):
        proc = {
            "tipo": "PROCEDIMENTO",
            "procedimento": self.proc,
            "valor": Decimal("100.00"),
            "parcelas": 1,
            "pagamentos": [{"forma": self.pix, "conta": self.conta, "valor": Decimal("100.00")}] if pagar_proc else [],
        }
        prod = {
            "tipo": "PRODUTOS",
            "itens": [{"produto": self.p, "quantidade": Decimal(qtd)}],
            "parcelas": parcelas_produto,
        }
        return [proc, prod]

    def criar(self, **kw):
        return criar_fatura(self.clinica, self.u_admin, "ADMIN", self.cliente, self.partes(**kw))

    def test_procedimento_a_vista_e_produto_parcelado(self):
        f = self.criar()
        cobs = list(f.cobrancas.order_by("id"))
        self.assertEqual(len(cobs), 2)
        proc, prod = cobs
        self.assertEqual(proc.status, Cobranca.PAGA)
        self.assertEqual(proc.parcelas.count(), 1)
        self.assertEqual(prod.status, Cobranca.ABERTA)
        self.assertEqual(prod.parcelas.count(), 3)
        self.assertEqual(prod.valor_total, Decimal("100.00"))
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("8"))

    def test_api_devolve_total_combinado(self):
        corpo = {
            "cliente": str(self.cliente.pk),
            "procedimentos": [{"procedimento": self.proc.pk, "valor": "100.00", "parcelas": 1}],
            "produtos": [{"itens": [{"produto": self.p.pk, "quantidade": "1"}], "parcelas": 2}],
        }
        r = self.api(self.u_sec).post("/api/financeiro/faturas/", corpo, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual(Decimal(d["total"]), Decimal("150.00"))
        self.assertEqual(len(d["partes"]), 2)
        self.assertEqual(d["status"], "ABERTA")
        lista = self.api(self.u_sec).get("/api/financeiro/faturas/").json()
        self.assertEqual(lista["count"], 1)

    def test_cancelar_produto_nao_mexe_no_procedimento_pago(self):
        f = self.criar()
        venda = f.cobrancas.get(origem_tipo=Cobranca.VENDA).venda
        cancelar_venda(venda, self.u_admin, "Cliente desistiu")
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("10"))
        proc = f.cobrancas.get(origem_tipo=Cobranca.ATENDIMENTO)
        proc.refresh_from_db()
        self.assertEqual(proc.status, Cobranca.PAGA)
        self.assertTrue(Pagamento.objects.filter(cobranca=proc, status=Pagamento.CONFIRMADO).exists())
        d = self.api(self.u_admin).get(f"/api/financeiro/faturas/{f.pk}/").json()
        self.assertEqual(Decimal(d["total"]), Decimal("100.00"))
        self.assertEqual(d["status"], "PAGA")

    def test_cancelar_procedimento_nao_mexe_no_produto(self):
        f = self.criar()
        proc = f.cobrancas.get(origem_tipo=Cobranca.ATENDIMENTO)
        cancelar_cobranca(proc, self.u_admin, "Erro de lançamento", destino=Cobranca.DESTINO_ESTORNO)
        prod = f.cobrancas.get(origem_tipo=Cobranca.VENDA)
        prod.refresh_from_db()
        self.assertEqual(prod.status, Cobranca.ABERTA)
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("8"))

    def test_cobranca_de_venda_nao_cancela_direto(self):
        f = self.criar()
        prod = f.cobrancas.get(origem_tipo=Cobranca.VENDA)
        r = self.api(self.u_admin).post(f"/api/financeiro/cobrancas/{prod.pk}/cancelar/", {"motivo": "Teste de rota"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("venda", r.json()["detail"].lower())
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("8"))

    def test_falha_em_uma_parte_desfaz_tudo(self):
        with self.assertRaises(RegraGestaoError):
            self.criar(qtd="99")
        self.assertEqual(Fatura.objects.count(), 0)
        self.assertEqual(Cobranca.objects.count(), 0)
        self.p.refresh_from_db()
        self.assertEqual(self.p.saldo, Decimal("10"))

    def test_procedimento_nao_pode_ser_cobrado_duas_vezes(self):
        self.criar()
        with self.assertRaises(RegraGestaoError):
            criar_fatura(self.clinica, self.u_admin, "ADMIN", self.cliente, [self.partes()[0]])

    def test_pagamento_maior_que_valor_do_procedimento(self):
        parte = self.partes()[0]
        parte["pagamentos"][0]["valor"] = Decimal("150.00")
        with self.assertRaises(RegraGestaoError):
            criar_fatura(self.clinica, self.u_admin, "ADMIN", self.cliente, [parte])
        self.assertEqual(Fatura.objects.count(), 0)

    def test_fatura_vazia_e_limite_de_partes(self):
        with self.assertRaises(RegraGestaoError):
            criar_fatura(self.clinica, self.u_admin, "ADMIN", self.cliente, [])
        with self.assertRaises(RegraGestaoError):
            criar_fatura(self.clinica, self.u_admin, "ADMIN", self.cliente, [{"tipo": "OUTRO"}])

    def test_procedimento_de_outro_cliente_e_barrado(self):
        from core.models import Cliente

        u = self.novo_usuario("52998224725", "Outro Cliente")
        outro = Cliente.objects.create(usuario=u, clinica=self.clinica, telefone="47999999998")
        with self.assertRaises(RegraGestaoError):
            criar_fatura(self.clinica, self.u_admin, "ADMIN", outro, [self.partes()[0]])

    def test_profissional_nao_acessa(self):
        r = self.api(self.u_prof).get("/api/financeiro/faturas/")
        self.assertEqual(r.status_code, 403)

    def test_lista_a_cobrar(self):
        r = self.api(self.u_admin).get("/api/financeiro/faturas/a-cobrar/").json()
        self.assertEqual(r["count"], 1)
        self.assertEqual(r["results"][0]["servico_nome"], self.proc.servico_nome)
        self.criar()
        r = self.api(self.u_admin).get("/api/financeiro/faturas/a-cobrar/").json()
        self.assertEqual(r["count"], 0)
        proc = self.proc
        cob = Cobranca.objects.get(origem_tipo=Cobranca.ATENDIMENTO, origem_id=str(proc.pk))
        cancelar_cobranca(cob, self.u_admin, "Erro de lançamento", destino=Cobranca.DESTINO_ESTORNO)
        r = self.api(self.u_admin).get("/api/financeiro/faturas/a-cobrar/").json()
        self.assertEqual(r["count"], 1)

    def test_a_cobrar_filtro_cliente_invalido(self):
        r = self.api(self.u_admin).get("/api/financeiro/faturas/a-cobrar/?cliente=zzz")
        self.assertEqual(r.status_code, 400)
