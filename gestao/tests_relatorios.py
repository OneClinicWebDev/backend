from decimal import Decimal

from core.models import Cliente, Clinica, ProcedimentoRealizado
from core.servicos_atendimento import concluir_atendimento

from .relatorios import RELATORIOS
from .servicos_estoque import registrar_entrada
from .servicos_faturas import criar_fatura
from .servicos_financeiro import criar_despesa
from .tests_base import BaseGestao


class RelatoriosTest(BaseGestao):
    def setUp(self):
        super().setUp()
        self.p = self.produto("Creme", preco="50.00")
        registrar_entrada(self.p, self.u_admin, Decimal("10"), Decimal("20"))
        ag = self.agendamento()
        concluir_atendimento(ag.pk, self.u_admin)
        self.proc = ProcedimentoRealizado.objects.get()
        criar_fatura(
            self.clinica, self.u_admin, "ADMIN", self.cliente,
            [
                {"tipo": "PROCEDIMENTO", "procedimento": self.proc, "valor": Decimal("100.00"), "parcelas": 1,
                 "pagamentos": [{"forma": self.pix, "conta": self.conta, "valor": Decimal("100.00")}]},
                {"tipo": "PRODUTOS", "itens": [{"produto": self.p, "quantidade": Decimal("2")}], "parcelas": 3},
            ],
        )
        criar_despesa(self.clinica, self.u_admin, {"descricao": "Aluguel", "valor": Decimal("30.00"), "vencimento": __import__("django").utils.timezone.localdate()})

    def get(self, usuario, tipo, **params):
        return self.api(usuario).get(f"/api/financeiro/relatorios/{tipo}/", params)

    def test_todos_os_relatorios_respondem_em_json(self):
        for tipo in RELATORIOS:
            r = self.get(self.u_admin, tipo)
            self.assertEqual(r.status_code, 200, f"{tipo}: {r.content[:300]}")
            self.assertIn("resumo", r.json())

    def test_todos_os_formatos_de_exportacao(self):
        for formato, assinatura in (("pdf", b"%PDF"), ("png", b"\x89PNG"), ("txt", b""), ("csv", b"")):
            r = self.get(self.u_admin, "receitas", formato=formato)
            self.assertEqual(r.status_code, 200, formato)
            self.assertTrue(r.content.startswith(assinatura) or formato in ("csv",), formato)
            self.assertIn("attachment", r["Content-Disposition"])

    def test_lucro_considera_custo_e_despesa(self):
        r = self.get(self.u_admin, "lucro").json()
        resumo = {i["rotulo"]: i["valor"] for i in r["resumo"]}
        self.assertEqual(resumo["Receita líquida"], "R$ 100,00")
        self.assertEqual(resumo["Despesas pagas"], "R$ 0,00")

    def test_pendencias_mostram_parcelas_do_produto(self):
        r = self.get(self.u_sec, "pendencias").json()
        resumo = {i["rotulo"]: i["valor"] for i in r["resumo"]}
        self.assertEqual(resumo["Parcelas em aberto"], "3")
        self.assertEqual(resumo["Total a receber"], "R$ 100,00")

    def test_filtro_por_varios_clientes(self):
        u2 = self.novo_usuario("52998224725", "Outro Cliente")
        outro = Cliente.objects.create(usuario=u2, clinica=self.clinica, telefone="47999999998")
        r = self.get(self.u_admin, "clientes", clientes=f"{self.cliente.pk},{outro.pk}").json()
        nomes = [l[0] for l in r["secoes"][0]["linhas"]]
        self.assertEqual(nomes, ["Cliente Teste"])
        r2 = self.get(self.u_admin, "clientes", clientes=str(outro.pk)).json()
        self.assertEqual(r2["secoes"], [])

    def test_secretaria_so_ve_relatorios_liberados(self):
        self.assertEqual(self.get(self.u_sec, "receitas").status_code, 200)
        self.assertEqual(self.get(self.u_sec, "lucro").status_code, 403)
        self.assertEqual(self.get(self.u_sec, "estoque").status_code, 403)
        lista = self.api(self.u_sec).get("/api/financeiro/relatorios/").json()
        self.assertEqual({i["tipo"] for i in lista}, {"receitas", "pendencias", "clientes"})

    def test_profissional_nao_acessa(self):
        self.assertEqual(self.get(self.u_prof, "receitas").status_code, 403)

    def test_filtros_invalidos_viram_mensagem_amigavel(self):
        for params in ({"clientes": "abc"}, {"produtos": "x"}, {"de": "2026-13-40"}, {"formato": "exe"}, {"de": "2026-12-20", "ate": "2026-01-01"}, {"de": "2020-01-01", "ate": "2026-12-01"}):
            r = self.get(self.u_admin, "receitas", **params)
            self.assertEqual(r.status_code, 400, params)
            self.assertIn("detail", r.json())
            self.assertNotIn("Traceback", r.content.decode())

    def test_relatorio_inexistente(self):
        self.assertEqual(self.get(self.u_admin, "segredo").status_code, 400)

    def test_filtro_de_outra_clinica_e_barrado(self):
        outra = Clinica.objects.create(cnpj="45723174000110", razao_social="Outra LTDA", nome_fantasia="Outra", telefone="47999999990")
        u = self.novo_usuario("16899535009", "Cliente Alheio")
        alheio = Cliente.objects.create(usuario=u, clinica=outra, telefone="47999999991")
        r = self.get(self.u_admin, "receitas", clientes=str(alheio.pk))
        self.assertEqual(r.status_code, 400)

    def test_csv_neutraliza_formulas(self):
        from .views_relatorios import _seguro

        self.assertEqual(_seguro("=1+1"), "'=1+1")
        self.assertEqual(_seguro("-R$ 10,00"), "-R$ 10,00")
        self.assertEqual(_seguro("@x"), "'@x")

    def test_exportacao_gera_auditoria(self):
        from core.models import Auditoria

        self.get(self.u_admin, "receitas", formato="csv")
        self.assertTrue(Auditoria.objects.filter(entidade="Relatorio").exists())

    def test_estoque_e_consumo_e_colaboradores(self):
        e = self.get(self.u_admin, "estoque").json()
        self.assertTrue(any("Posição" in s["titulo"] for s in e["secoes"]))
        self.assertEqual(self.get(self.u_admin, "colaboradores").status_code, 200)
        self.assertEqual(self.get(self.u_admin, "consumo").status_code, 200)
