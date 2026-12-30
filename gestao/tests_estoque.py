from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from .erros import RegraGestaoError
from .models_estoque import Lote, Movimentacao
from .servicos_estoque import (
    ajustar_contagem,
    baixar,
    registrar_entrada,
    registrar_perda,
)
from .tests_base import BaseGestao


class EstoqueServicoTest(BaseGestao):
    def test_entrada_cria_lote_e_saldo(self):
        p = self.produto()
        registrar_entrada(p, self.u_admin, Decimal("10"), Decimal("5"))
        p.refresh_from_db()
        self.assertEqual(p.saldo, Decimal("10"))
        self.assertEqual(p.custo_medio, Decimal("5"))
        self.assertEqual(Lote.objects.filter(produto=p).count(), 1)

    def test_custo_medio_ponderado(self):
        p = self.produto()
        registrar_entrada(p, self.u_admin, Decimal("10"), Decimal("10"))
        registrar_entrada(p, self.u_admin, Decimal("10"), Decimal("20"))
        p.refresh_from_db()
        self.assertEqual(p.custo_medio, Decimal("15"))

    def test_fefo_consome_lote_que_vence_primeiro(self):
        p = self.produto()
        hoje = timezone.localdate()
        registrar_entrada(p, self.u_admin, Decimal("5"), Decimal("1"), validade=hoje + timedelta(days=90), numero_lote="B")
        registrar_entrada(p, self.u_admin, Decimal("5"), Decimal("1"), validade=hoje + timedelta(days=10), numero_lote="A")
        baixar(p, self.u_admin, Decimal("3"), Movimentacao.SAIDA_USO)
        self.assertEqual(Lote.objects.get(produto=p, numero="A").quantidade_atual, Decimal("2"))
        self.assertEqual(Lote.objects.get(produto=p, numero="B").quantidade_atual, Decimal("5"))

    def test_saldo_nao_fica_negativo(self):
        p = self.produto()
        registrar_entrada(p, self.u_admin, Decimal("2"), Decimal("1"))
        with self.assertRaises(RegraGestaoError):
            baixar(p, self.u_admin, Decimal("3"), Movimentacao.SAIDA_USO)
        p.refresh_from_db()
        self.assertEqual(p.saldo, Decimal("2"))

    def test_validade_passada_na_entrada_e_recusada(self):
        p = self.produto()
        with self.assertRaises(RegraGestaoError):
            registrar_entrada(p, self.u_admin, Decimal("1"), Decimal("1"), validade=timezone.localdate() - timedelta(days=1))

    def test_controla_validade_exige_data(self):
        p = self.produto(controla_validade=True)
        with self.assertRaises(RegraGestaoError):
            registrar_entrada(p, self.u_admin, Decimal("1"), Decimal("1"))

    def test_lote_vencido_nao_e_usado(self):
        p = self.produto()
        registrar_entrada(p, self.u_admin, Decimal("5"), Decimal("1"), validade=timezone.localdate() + timedelta(days=1))
        Lote.objects.filter(produto=p).update(validade=timezone.localdate() - timedelta(days=1))
        with self.assertRaises(RegraGestaoError):
            baixar(p, self.u_admin, Decimal("1"), Movimentacao.SAIDA_USO)

    def test_perda_exige_motivo_e_tira_do_saldo(self):
        p = self.produto()
        registrar_entrada(p, self.u_admin, Decimal("5"), Decimal("1"))
        with self.assertRaises(RegraGestaoError):
            registrar_perda(p, self.u_admin, Decimal("1"), "")
        registrar_perda(p, self.u_admin, Decimal("2"), "Frasco quebrado")
        p.refresh_from_db()
        self.assertEqual(p.saldo, Decimal("3"))

    def test_ajuste_de_contagem(self):
        p = self.produto()
        registrar_entrada(p, self.u_admin, Decimal("5"), Decimal("1"))
        ajustar_contagem(p, self.u_admin, Decimal("8"), "Contagem física")
        p.refresh_from_db()
        self.assertEqual(p.saldo, Decimal("8"))
        self.assertEqual(sum(l.quantidade_atual for l in p.lotes.all()), Decimal("8"))

    def test_movimentacao_e_imutavel(self):
        p = self.produto()
        registrar_entrada(p, self.u_admin, Decimal("5"), Decimal("1"))
        m = Movimentacao.objects.first()
        m.motivo = "x"
        with self.assertRaises(Exception):
            m.save()
        with self.assertRaises(Exception):
            Movimentacao.objects.all().delete()


class EstoqueApiTest(BaseGestao):
    def test_secretaria_cria_produto_e_profissional_nao(self):
        corpo = {"nome": "Sérum", "tipo": "USO", "unidade": "ML"}
        r = self.api(self.u_sec).post("/api/estoque/produtos/", corpo, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.api(self.u_prof).post("/api/estoque/produtos/", corpo, format="json")
        self.assertEqual(r.status_code, 403)

    def test_produto_de_venda_exige_preco(self):
        r = self.api(self.u_admin).post("/api/estoque/produtos/", {"nome": "Creme", "tipo": "VENDA", "unidade": "UN"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_nome_duplicado_e_recusado(self):
        self.produto("Ácido")
        r = self.api(self.u_admin).post("/api/estoque/produtos/", {"nome": "ácido", "tipo": "USO", "unidade": "UN"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_nao_inativa_com_saldo(self):
        p = self.produto()
        registrar_entrada(p, self.u_admin, Decimal("5"), Decimal("1"))
        r = self.api(self.u_admin).patch(f"/api/estoque/produtos/{p.pk}/", {"ativo": False}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("Traceback", r.content.decode())

    def test_entrada_via_api_e_ajuste_so_admin(self):
        p = self.produto()
        r = self.api(self.u_sec).post(f"/api/estoque/produtos/{p.pk}/entrada/", {"quantidade": "5", "custo_unitario": "2"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.api(self.u_sec).post(f"/api/estoque/produtos/{p.pk}/ajuste/", {"quantidade_contada": "3", "motivo": "Contagem"}, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.api(self.u_admin).post(f"/api/estoque/produtos/{p.pk}/ajuste/", {"quantidade_contada": "3", "motivo": "Contagem"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_profissional_ve_apenas_lista_leve(self):
        self.produto()
        r = self.api(self.u_prof).get("/api/estoque/produtos/leves/")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("custo_medio", r.json()[0])
        self.assertEqual(self.api(self.u_prof).get("/api/estoque/produtos/").status_code, 403)

    def test_lista_paginada(self):
        self.produto()
        r = self.api(self.u_admin).get("/api/estoque/produtos/")
        self.assertIn("count", r.json())

    def test_kit_um_alvo_e_sem_duplicados(self):
        p = self.produto()
        corpo = {"servico": self.servico.pk, "momento_baixa": "CONCLUIR", "itens": [{"produto": p.pk, "quantidade": "1"}]}
        self.assertEqual(self.api(self.u_admin).post("/api/estoque/kits/", corpo, format="json").status_code, 201)
        self.assertEqual(self.api(self.u_admin).post("/api/estoque/kits/", corpo, format="json").status_code, 400)
        self.assertEqual(self.api(self.u_sec).post("/api/estoque/kits/", corpo, format="json").status_code, 403)

    def test_busca_limitada_nao_quebra(self):
        r = self.api(self.u_admin).get("/api/estoque/produtos/", {"busca": "x" * 500})
        self.assertEqual(r.status_code, 200)

    def test_data_invalida_no_filtro(self):
        r = self.api(self.u_admin).get("/api/estoque/movimentacoes/", {"de": "abc"})
        self.assertEqual(r.status_code, 400)
