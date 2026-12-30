from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views_estoque as e
from . import views_extratos as x
from . import views_financeiro as f
from . import views_relatorios as r

roteador = SimpleRouter()
roteador.register("estoque/categorias-produto", e.CategoriaProdutoViewSet, basename="gestao-categoria-produto")
roteador.register("estoque/produtos", e.ProdutoViewSet, basename="gestao-produto")
roteador.register("estoque/movimentacoes", e.MovimentacaoViewSet, basename="gestao-movimentacao")
roteador.register("estoque/kits", e.KitViewSet, basename="gestao-kit")
roteador.register("estoque/consumos", e.ConsumoViewSet, basename="gestao-consumo")
roteador.register("estoque/vendas", f.VendaViewSet, basename="gestao-venda")
roteador.register("financeiro/formas-pagamento", f.FormaPagamentoViewSet, basename="gestao-forma")
roteador.register("financeiro/contas", f.ContaViewSet, basename="gestao-conta")
roteador.register("financeiro/categorias", f.CategoriaFinanceiraViewSet, basename="gestao-categoria-fin")
roteador.register("financeiro/cobrancas", f.CobrancaViewSet, basename="gestao-cobranca")
roteador.register("financeiro/faturas", f.FaturaViewSet, basename="gestao-fatura")
roteador.register("financeiro/pagamentos", f.PagamentoViewSet, basename="gestao-pagamento")
roteador.register("financeiro/despesas", f.DespesaViewSet, basename="gestao-despesa")
roteador.register("financeiro/creditos", f.CreditoViewSet, basename="gestao-credito")
roteador.register("financeiro/fechamentos", f.FechamentoViewSet, basename="gestao-fechamento")

urlpatterns = [
    path("financeiro/resumo/", f.ResumoView.as_view(), name="gestao-resumo"),
    path("financeiro/caixa-dia/", f.CaixaDiaView.as_view(), name="gestao-caixa-dia"),
    path("financeiro/extratos/clinica/", x.ExtratoClinicaView.as_view(), name="gestao-extrato-clinica"),
    path("financeiro/extratos/cliente/", x.ExtratoClienteView.as_view(), name="gestao-extrato-cliente"),
    path("financeiro/relatorios/", r.RelatorioListaView.as_view(), name="gestao-relatorios"),
    path("financeiro/relatorios/<str:tipo>/", r.RelatorioView.as_view(), name="gestao-relatorio"),
    path("alertas/", f.AlertasView.as_view(), name="gestao-alertas"),
] + roteador.urls
