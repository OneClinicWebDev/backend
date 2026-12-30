from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from django.utils import timezone

from core.models import Cliente, Colaborador, ProcedimentoRealizado, Servico

from .erros import RegraGestaoError
from .extratos import (
    ORIGENS,
    data_br,
    data_hora_br,
    moeda,
)
from .models_estoque import ItemConsumo, Lote, Movimentacao, Produto
from .models_financeiro import (
    CategoriaFinanceira,
    Cobranca,
    Despesa,
    FormaPagamento,
    ItemVenda,
    Pagamento,
    Parcela,
)

ZERO = Decimal("0.00")
MAX_FILTRO = 50
MAX_DIAS = 731

CUSTO = ExpressionWrapper(
    F("quantidade") * F("custo_unitario"),
    output_field=DecimalField(max_digits=18, decimal_places=4),
)
CUSTO_CONSUMO = ExpressionWrapper(
    (F("quantidade_baixada") - F("quantidade_devolvida")) * F("custo_unitario"),
    output_field=DecimalField(max_digits=18, decimal_places=4),
)

TIPOS_MOV = dict(Movimentacao.TIPO_CHOICES)
STATUS_DESPESA = {"ABERTA": "Aberta", "PAGA": "Paga", "CANCELADA": "Cancelada"}


def qtd(valor):
    texto = f"{Decimal(str(valor or 0)):.3f}".rstrip("0").rstrip(".")
    return (texto or "0").replace(".", ",")


def d(valor):
    return Decimal(str(valor or 0))


class Filtros:
    def __init__(self):
        self.inicio = None
        self.fim = None
        self.clientes = []
        self.profissionais = []
        self.produtos = []
        self.servicos = []
        self.formas = []
        self.categorias = []
        self.status = []
        self.origens = []
        self.situacao = ""
        self.limite = 400
        self.descricao = []


def _lista(params, nome, conversor, rotulo):
    bruto = str(params.get(nome, "")).strip()

    if not bruto:
        return []

    partes = [p.strip() for p in bruto.split(",") if p.strip()]

    if len(partes) > MAX_FILTRO:
        raise RegraGestaoError(f"Selecione no máximo {MAX_FILTRO} itens em {rotulo}.")

    try:
        return list(dict.fromkeys(conversor(p) for p in partes))
    except (ValueError, TypeError):
        raise RegraGestaoError(f"Um identificador informado em {rotulo} é inválido.")


def _data(params, nome):
    bruto = params.get(nome)

    if not bruto:
        return None

    try:
        return date.fromisoformat(bruto)
    except ValueError:
        raise RegraGestaoError(
            f"A data do filtro '{nome}' é inválida. Use o formato AAAA-MM-DD."
        )


def ler_filtros(clinica, params, periodo_obrigatorio=True, limite=400):
    f = Filtros()
    f.limite = limite
    hoje = timezone.localdate()
    f.inicio = _data(params, "de")
    f.fim = _data(params, "ate")

    if periodo_obrigatorio:
        f.inicio = f.inicio or hoje.replace(day=1)
        f.fim = f.fim or hoje

    if f.inicio and f.fim:
        if f.inicio > f.fim:
            raise RegraGestaoError("A data inicial não pode ser maior que a final.")

        if (f.fim - f.inicio).days > MAX_DIAS:
            raise RegraGestaoError("O período do relatório pode ter no máximo 24 meses.")

    if f.inicio and f.inicio < hoje.replace(year=hoje.year - 6):
        raise RegraGestaoError("O relatório só pode consultar os últimos 6 anos.")

    f.clientes = _lista(params, "clientes", UUID, "clientes")
    f.profissionais = _lista(params, "profissionais", UUID, "profissionais")
    f.produtos = _lista(params, "produtos", int, "produtos")
    f.servicos = _lista(params, "servicos", int, "procedimentos")
    f.formas = _lista(params, "formas", int, "formas de pagamento")
    f.categorias = _lista(params, "categorias", int, "categorias")
    f.status = _lista(params, "status", str, "status")
    f.origens = _lista(params, "origens", str, "origens")
    f.situacao = str(params.get("situacao", "")).strip()[:20]

    _validar_pertencimento(clinica, f)
    return f


def _nomes(qs, campo):
    return [str(getattr(o, campo)) for o in qs]


def _resumir(rotulo, nomes):
    if len(nomes) <= 3:
        return f"{rotulo}: {', '.join(nomes)}"

    return f"{rotulo}: {', '.join(nomes[:3])} e mais {len(nomes) - 3}"


def _validar_pertencimento(clinica, f):
    if f.clientes:
        qs = list(Cliente.objects.filter(pk__in=f.clientes, clinica=clinica).select_related("usuario"))

        if len(qs) != len(f.clientes):
            raise RegraGestaoError("Um dos clientes filtrados não pertence a esta clínica.")

        f.descricao.append(_resumir("Clientes", [c.usuario.nome_completo for c in qs]))

    if f.profissionais:
        qs = list(Colaborador.objects.filter(pk__in=f.profissionais, clinica=clinica).select_related("usuario"))

        if len(qs) != len(f.profissionais):
            raise RegraGestaoError("Um dos colaboradores filtrados não pertence a esta clínica.")

        f.descricao.append(_resumir("Colaboradores", [c.usuario.nome_completo for c in qs]))

    if f.produtos:
        qs = list(Produto.objects.filter(pk__in=f.produtos, clinica=clinica))

        if len(qs) != len(f.produtos):
            raise RegraGestaoError("Um dos produtos filtrados não pertence a esta clínica.")

        f.descricao.append(_resumir("Produtos", _nomes(qs, "nome")))

    if f.servicos:
        qs = list(Servico.objects.filter(pk__in=f.servicos, clinica=clinica))

        if len(qs) != len(f.servicos):
            raise RegraGestaoError("Um dos procedimentos filtrados não pertence a esta clínica.")

        f.descricao.append(_resumir("Procedimentos", _nomes(qs, "nome")))

    if f.formas:
        qs = list(FormaPagamento.objects.filter(pk__in=f.formas, clinica=clinica))

        if len(qs) != len(f.formas):
            raise RegraGestaoError("Uma das formas de pagamento filtradas não pertence a esta clínica.")

        f.descricao.append(_resumir("Formas", _nomes(qs, "nome")))

    if f.categorias:
        qs = list(CategoriaFinanceira.objects.filter(pk__in=f.categorias, clinica=clinica))
        produtos_cat = list(Produto.objects.filter(categoria_id__in=f.categorias, clinica=clinica)[:1])

        if not qs and not produtos_cat:
            raise RegraGestaoError("Uma das categorias filtradas não pertence a esta clínica.")

        f.descricao.append(f"{len(f.categorias)} categoria(s)")

    if f.status:
        f.descricao.append("Status: " + ", ".join(f.status))

    if f.origens:
        f.descricao.append("Origens: " + ", ".join(ORIGENS.get(o, o) for o in f.origens))


def _sec(f, titulo, colunas, linhas, nota=""):
    total = len(linhas)

    if total > f.limite:
        linhas = linhas[: f.limite]
        nota = nota or f"Exibindo as primeiras {f.limite} de {total} linhas. Refine os filtros ou exporte em CSV para ver tudo."

    return {"titulo": titulo, "colunas": colunas, "linhas": linhas, "nota": nota}


def _nome_cliente_map(ids):
    ids = [i for i in ids if i]
    return {
        c.pk: c.usuario.nome_completo
        for c in Cliente.objects.filter(pk__in=ids).select_related("usuario")
    }


def _tom(valor):
    return "positivo" if valor >= 0 else "negativo"


def rel_receitas(clinica, f):
    qs = Pagamento.objects.filter(
        clinica=clinica,
        status=Pagamento.CONFIRMADO,
        data_pagamento__gte=f.inicio,
        data_pagamento__lte=f.fim,
    )

    if f.clientes:
        qs = qs.filter(cobranca__cliente_id__in=f.clientes)

    if f.formas:
        qs = qs.filter(forma_id__in=f.formas)

    if f.origens:
        qs = qs.filter(cobranca__origem_tipo__in=f.origens)

    bruto = qs.aggregate(t=Sum("valor"))["t"] or ZERO
    taxas = qs.aggregate(t=Sum("valor_taxa"))["t"] or ZERO
    liquido = qs.aggregate(t=Sum("valor_liquido"))["t"] or ZERO
    resumo = [
        ("Recebimentos", str(qs.count()), "neutro"),
        ("Receita recebida", moeda(bruto), "neutro"),
        ("Taxas de pagamento", moeda(taxas), "neutro"),
        ("Receita líquida", moeda(liquido), "positivo"),
    ]
    por_forma = qs.values("forma__nome").annotate(t=Sum("valor"), n=Sum("valor_taxa")).order_by("-t")
    por_origem = qs.values("cobranca__origem_tipo").annotate(t=Sum("valor")).order_by("-t")
    por_cliente = qs.values("cobranca__cliente_id").annotate(t=Sum("valor")).order_by("-t")
    nomes = _nome_cliente_map([r["cobranca__cliente_id"] for r in por_cliente])
    linhas = qs.select_related("forma", "conta", "cobranca__cliente__usuario").order_by("data_pagamento", "id")
    secoes = [
        _sec(f, "Por forma de pagamento", [("Forma", "l", 3), ("Taxas", "r", 1.5), ("Valor", "r", 2)],
             [[r["forma__nome"], moeda(r["n"]), moeda(r["t"])] for r in por_forma]),
        _sec(f, "Por origem", [("Origem", "l", 3), ("Valor", "r", 2)],
             [[ORIGENS.get(r["cobranca__origem_tipo"], r["cobranca__origem_tipo"]), moeda(r["t"])] for r in por_origem]),
        _sec(f, "Por cliente", [("Cliente", "l", 3), ("Valor", "r", 2)],
             [[nomes.get(r["cobranca__cliente_id"], "Sem cliente"), moeda(r["t"])] for r in por_cliente]),
        _sec(f, "Recebimentos", [("Data", "l", 1.2), ("Cliente", "l", 2.4), ("Descrição", "l", 3), ("Forma", "l", 1.8), ("Valor", "r", 1.6)],
             [[data_br(p.data_pagamento),
               p.cobranca.cliente.usuario.nome_completo if p.cobranca.cliente_id else "-",
               p.cobranca.descricao, p.forma.nome, moeda(p.valor)] for p in linhas[: f.limite + 1]]),
    ]
    return "Relatório de receitas", resumo, secoes


def rel_pendencias(clinica, f):
    hoje = timezone.localdate()
    qs = Parcela.objects.filter(
        cobranca__clinica=clinica,
        cobranca__status__in=[Cobranca.ABERTA, Cobranca.PARCIAL],
        valor_pago__lt=F("valor"),
    )

    if f.inicio:
        qs = qs.filter(vencimento__gte=f.inicio)

    if f.fim:
        qs = qs.filter(vencimento__lte=f.fim)

    if f.clientes:
        qs = qs.filter(cobranca__cliente_id__in=f.clientes)

    if f.origens:
        qs = qs.filter(cobranca__origem_tipo__in=f.origens)

    if f.situacao == "atrasadas":
        qs = qs.filter(vencimento__lt=hoje)
        f.descricao.append("Somente atrasadas")

    saldo = ExpressionWrapper(F("valor") - F("valor_pago"), output_field=DecimalField(max_digits=14, decimal_places=2))
    total = qs.aggregate(t=Sum(saldo))["t"] or ZERO
    atrasado = qs.filter(vencimento__lt=hoje).aggregate(t=Sum(saldo))["t"] or ZERO
    resumo = [
        ("Parcelas em aberto", str(qs.count()), "neutro"),
        ("Total a receber", moeda(total), "neutro"),
        ("Em atraso", moeda(atrasado), "negativo" if atrasado > 0 else "neutro"),
        ("A vencer", moeda(total - atrasado), "neutro"),
    ]
    por_cliente = qs.values("cobranca__cliente_id").annotate(t=Sum(saldo)).order_by("-t")
    nomes = _nome_cliente_map([r["cobranca__cliente_id"] for r in por_cliente])
    linhas = qs.select_related("cobranca__cliente__usuario").order_by("vencimento", "id")
    secoes = [
        _sec(f, "Por cliente", [("Cliente", "l", 3), ("Saldo", "r", 2)],
             [[nomes.get(r["cobranca__cliente_id"], "Sem cliente"), moeda(r["t"])] for r in por_cliente]),
        _sec(f, "Parcelas", [("Vencimento", "l", 1.3), ("Cliente", "l", 2.4), ("Descrição", "l", 3), ("Atraso", "r", 1), ("Saldo", "r", 1.6)],
             [[data_br(p.vencimento),
               p.cobranca.cliente.usuario.nome_completo if p.cobranca.cliente_id else "-",
               f"{p.cobranca.descricao} ({p.numero}ª)",
               f"{(hoje - p.vencimento).days} d" if p.vencimento < hoje else "-",
               moeda(p.valor - p.valor_pago)] for p in linhas[: f.limite + 1]]),
    ]
    return "Relatório de pendências", resumo, secoes


def _custo_por_procedimento(ids):
    mapa = defaultdict(lambda: ZERO)

    for r in (
        ItemConsumo.objects.filter(consumo__procedimento_id__in=ids)
        .values("consumo__procedimento_id")
        .annotate(t=Sum(CUSTO_CONSUMO))
    ):
        mapa[r["consumo__procedimento_id"]] = d(r["t"])

    return mapa


def _procedimentos(clinica, f):
    qs = ProcedimentoRealizado.objects.filter(
        clinica=clinica,
        status=ProcedimentoRealizado.REALIZADO,
        realizado_em__date__gte=f.inicio,
        realizado_em__date__lte=f.fim,
    )

    if f.clientes:
        qs = qs.filter(cliente_id__in=f.clientes)

    if f.profissionais:
        qs = qs.filter(profissional_id__in=f.profissionais)

    if f.servicos:
        qs = qs.filter(servico_id__in=f.servicos)

    return qs


def rel_atendimentos(clinica, f):
    qs = _procedimentos(clinica, f)
    itens = list(qs.order_by("realizado_em", "id")[:5000])
    custos = _custo_por_procedimento([p.pk for p in itens])
    faturado = sum((p.valor for p in itens), ZERO)
    custo = sum(custos.values(), ZERO)
    resumo = [
        ("Atendimentos", str(len(itens)), "neutro"),
        ("Faturado", moeda(faturado), "neutro"),
        ("Custo de insumos", moeda(custo), "neutro"),
        ("Margem", moeda(faturado - custo), _tom(faturado - custo)),
    ]
    por_prof = defaultdict(lambda: [0, ZERO, ZERO])
    por_serv = defaultdict(lambda: [0, ZERO, ZERO])

    for p in itens:
        for chave, mapa in ((p.profissional_nome, por_prof), (p.servico_nome, por_serv)):
            mapa[chave][0] += 1
            mapa[chave][1] += p.valor
            mapa[chave][2] += custos[p.pk]

    def agrupar(mapa):
        return [[k, str(v[0]), moeda(v[1]), moeda(v[2]), moeda(v[1] - v[2])]
                for k, v in sorted(mapa.items(), key=lambda x: -x[1][1])]

    cols = [("Nome", "l", 3), ("Qtde", "r", 1), ("Faturado", "r", 1.8), ("Custo", "r", 1.6), ("Margem", "r", 1.8)]
    secoes = [
        _sec(f, "Por colaborador", cols, agrupar(por_prof)),
        _sec(f, "Por procedimento", cols, agrupar(por_serv)),
        _sec(f, "Atendimentos", [("Data", "l", 1.3), ("Cliente", "l", 2.4), ("Procedimento", "l", 2.4), ("Colaborador", "l", 2.2), ("Valor", "r", 1.5), ("Custo", "r", 1.3)],
             [[data_br(timezone.localtime(p.realizado_em)), p.cliente_nome, p.servico_nome, p.profissional_nome, moeda(p.valor), moeda(custos[p.pk])] for p in itens]),
    ]
    return "Relatório de atendimentos", resumo, secoes


def rel_produtos(clinica, f):
    qs = ItemVenda.objects.filter(
        venda__clinica=clinica,
        venda__cancelada=False,
        venda__created_at__date__gte=f.inicio,
        venda__created_at__date__lte=f.fim,
    )

    if f.produtos:
        qs = qs.filter(produto_id__in=f.produtos)

    if f.clientes:
        qs = qs.filter(venda__cliente_id__in=f.clientes)

    if f.profissionais:
        qs = qs.filter(venda__vendedor_id__in=f.profissionais)

    receita = qs.aggregate(t=Sum("total"))["t"] or ZERO
    custo = qs.aggregate(t=Sum(CUSTO))["t"] or ZERO
    resumo = [
        ("Itens vendidos", qtd(qs.aggregate(t=Sum("quantidade"))["t"]), "neutro"),
        ("Receita de vendas", moeda(receita), "neutro"),
        ("Custo dos produtos", moeda(d(custo)), "neutro"),
        ("Lucro bruto", moeda(receita - d(custo)), _tom(receita - d(custo))),
    ]
    por_produto = qs.values("produto__nome", "produto__unidade").annotate(q=Sum("quantidade"), r=Sum("total"), c=Sum(CUSTO)).order_by("-r")
    linhas = qs.select_related("produto", "venda__cliente__usuario", "venda__vendedor__usuario").order_by("venda__created_at", "id")
    secoes = [
        _sec(f, "Por produto", [("Produto", "l", 3), ("Qtde", "r", 1), ("Receita", "r", 1.8), ("Custo", "r", 1.6), ("Lucro", "r", 1.8)],
             [[r["produto__nome"], f"{qtd(r['q'])} {r['produto__unidade']}", moeda(r["r"]), moeda(d(r["c"])), moeda(r["r"] - d(r["c"]))] for r in por_produto]),
        _sec(f, "Vendas", [("Data", "l", 1.2), ("Cliente", "l", 2.4), ("Produto", "l", 2.6), ("Qtde", "r", 0.9), ("Total", "r", 1.5)],
             [[data_br(timezone.localtime(i.venda.created_at)),
               i.venda.cliente.usuario.nome_completo if i.venda.cliente_id else "Consumidor",
               i.produto.nome, qtd(i.quantidade), moeda(i.total)] for i in linhas[: f.limite + 1]]),
    ]
    return "Relatório de vendas de produtos", resumo, secoes


def rel_estoque(clinica, f):
    hoje = timezone.localdate()
    produtos = Produto.objects.filter(clinica=clinica, ativo=True).select_related("categoria").order_by("nome")

    if f.produtos:
        produtos = produtos.filter(pk__in=f.produtos)

    if f.categorias:
        produtos = produtos.filter(categoria_id__in=f.categorias)

    produtos = list(produtos)
    valor_total = sum((p.saldo * p.custo_medio for p in produtos), ZERO)
    abaixo = [p for p in produtos if p.saldo <= p.estoque_minimo and p.estoque_minimo > 0]
    zerados = [p for p in produtos if p.saldo <= 0]
    resumo = [
        ("Produtos ativos", str(len(produtos)), "neutro"),
        ("Valor em estoque", moeda(valor_total), "neutro"),
        ("Abaixo do mínimo", str(len(abaixo)), "negativo" if abaixo else "neutro"),
        ("Zerados", str(len(zerados)), "negativo" if zerados else "neutro"),
    ]

    def situacao(p):
        if p.saldo <= 0:
            return "Zerado"

        if p.estoque_minimo > 0 and p.saldo <= p.estoque_minimo:
            return "Abaixo do mínimo"

        return "Normal"

    lotes = Lote.objects.filter(produto__clinica=clinica, quantidade_atual__gt=0, validade__isnull=False, validade__lte=hoje + timedelta(days=60)).select_related("produto").order_by("validade")

    if f.produtos:
        lotes = lotes.filter(produto_id__in=f.produtos)

    movs = Movimentacao.objects.filter(clinica=clinica, created_at__date__gte=f.inicio, created_at__date__lte=f.fim).select_related("produto", "usuario").order_by("created_at", "id")

    if f.produtos:
        movs = movs.filter(produto_id__in=f.produtos)

    if f.status:
        movs = movs.filter(tipo__in=f.status)

    secoes = [
        _sec(f, "Posição atual", [("Produto", "l", 3), ("Saldo", "r", 1.4), ("Mínimo", "r", 1.1), ("Custo médio", "r", 1.4), ("Valor", "r", 1.6), ("Situação", "l", 1.8)],
             [[p.nome, f"{qtd(p.saldo)} {p.unidade}", qtd(p.estoque_minimo), moeda(p.custo_medio), moeda(p.saldo * p.custo_medio), situacao(p)] for p in produtos]),
        _sec(f, "Lotes vencidos ou a vencer em 60 dias", [("Produto", "l", 3), ("Lote", "l", 1.5), ("Validade", "l", 1.3), ("Quantidade", "r", 1.3)],
             [[l.produto.nome, l.numero or "-", data_br(l.validade) + (" (vencido)" if l.validade < hoje else ""), qtd(l.quantidade_atual)] for l in lotes[: f.limite + 1]]),
        _sec(f, "Movimentações do período", [("Data", "l", 1.5), ("Produto", "l", 2.6), ("Tipo", "l", 2), ("Qtde", "r", 1), ("Saldo", "r", 1.2)],
             [[data_hora_br(m.created_at), m.produto.nome, TIPOS_MOV.get(m.tipo, m.tipo), qtd(m.quantidade), qtd(m.saldo_apos)] for m in movs[: f.limite + 1]]),
    ]
    return "Relatório de estoque", resumo, secoes


def rel_consumo(clinica, f):
    qs = ItemConsumo.objects.filter(
        consumo__clinica=clinica,
        consumo__created_at__date__gte=f.inicio,
        consumo__created_at__date__lte=f.fim,
    )

    if f.produtos:
        qs = qs.filter(produto_id__in=f.produtos)

    if f.clientes:
        qs = qs.filter(consumo__cliente_id__in=f.clientes)

    if f.profissionais:
        qs = qs.filter(consumo__procedimento__profissional_id__in=f.profissionais)

    if f.servicos:
        qs = qs.filter(consumo__procedimento__servico_id__in=f.servicos)

    custo = d(qs.aggregate(t=Sum(CUSTO_CONSUMO))["t"])
    resumo = [
        ("Consumos", str(qs.values("consumo_id").distinct().count()), "neutro"),
        ("Custo total de insumos", moeda(custo), "neutro"),
    ]
    cols = [("Nome", "l", 3), ("Quantidade", "r", 1.5), ("Custo", "r", 1.8)]
    por_produto = qs.values("produto__nome", "produto__unidade").annotate(q=Sum(F("quantidade_baixada") - F("quantidade_devolvida")), c=Sum(CUSTO_CONSUMO)).order_by("-c")
    por_prof = qs.values("consumo__procedimento__profissional_nome").annotate(q=Sum(F("quantidade_baixada") - F("quantidade_devolvida")), c=Sum(CUSTO_CONSUMO)).order_by("-c")
    por_serv = qs.values("consumo__procedimento__servico_nome").annotate(q=Sum(F("quantidade_baixada") - F("quantidade_devolvida")), c=Sum(CUSTO_CONSUMO)).order_by("-c")
    secoes = [
        _sec(f, "Por produto", cols, [[r["produto__nome"], f"{qtd(r['q'])} {r['produto__unidade']}", moeda(d(r["c"]))] for r in por_produto]),
        _sec(f, "Por colaborador", cols, [[r["consumo__procedimento__profissional_nome"] or "Sem atendimento", qtd(r["q"]), moeda(d(r["c"]))] for r in por_prof]),
        _sec(f, "Por procedimento", cols, [[r["consumo__procedimento__servico_nome"] or "Sem atendimento", qtd(r["q"]), moeda(d(r["c"]))] for r in por_serv]),
    ]
    return "Relatório de consumo de insumos", resumo, secoes


def rel_despesas(clinica, f):
    qs = Despesa.objects.filter(clinica=clinica, vencimento__gte=f.inicio, vencimento__lte=f.fim).select_related("categoria")

    if f.categorias:
        qs = qs.filter(categoria_id__in=f.categorias)

    if f.status:
        qs = qs.filter(status__in=f.status)

    if f.formas:
        qs = qs.filter(forma_id__in=f.formas)

    ativas = qs.exclude(status=Despesa.CANCELADA)
    pagas = d(ativas.filter(status=Despesa.PAGA).aggregate(t=Sum("valor"))["t"])
    abertas = d(ativas.filter(status=Despesa.ABERTA).aggregate(t=Sum("valor"))["t"])
    atrasadas = d(ativas.filter(status=Despesa.ABERTA, vencimento__lt=timezone.localdate()).aggregate(t=Sum("valor"))["t"])
    resumo = [
        ("Despesas no período", moeda(pagas + abertas), "neutro"),
        ("Pagas", moeda(pagas), "neutro"),
        ("Em aberto", moeda(abertas), "neutro"),
        ("Em atraso", moeda(atrasadas), "negativo" if atrasadas > 0 else "neutro"),
    ]
    por_cat = ativas.values("categoria__nome").annotate(t=Sum("valor")).order_by("-t")
    secoes = [
        _sec(f, "Por categoria", [("Categoria", "l", 3), ("Valor", "r", 2)],
             [[r["categoria__nome"] or "Sem categoria", moeda(r["t"])] for r in por_cat]),
        _sec(f, "Despesas", [("Vencimento", "l", 1.3), ("Descrição", "l", 3), ("Categoria", "l", 2), ("Status", "l", 1.2), ("Valor", "r", 1.6)],
             [[data_br(x.vencimento), x.descricao, x.categoria.nome if x.categoria_id else "Sem categoria", STATUS_DESPESA.get(x.status, x.status), moeda(x.valor)] for x in qs.order_by("vencimento", "id")[: f.limite + 1]]),
    ]
    return "Relatório de despesas", resumo, secoes


def rel_lucro(clinica, f):
    meses = {}

    def mes(chave):
        return meses.setdefault(chave, {"rec": ZERO, "ven": ZERO, "ins": ZERO, "des": ZERO})

    pag = Pagamento.objects.filter(clinica=clinica, status=Pagamento.CONFIRMADO, data_pagamento__gte=f.inicio, data_pagamento__lte=f.fim)

    if f.formas:
        pag = pag.filter(forma_id__in=f.formas)

    for p in pag.values("data_pagamento__year", "data_pagamento__month").annotate(t=Sum("valor_liquido")):
        mes((p["data_pagamento__year"], p["data_pagamento__month"]))["rec"] += d(p["t"])

    vendas = ItemVenda.objects.filter(venda__clinica=clinica, venda__cancelada=False, venda__created_at__date__gte=f.inicio, venda__created_at__date__lte=f.fim)

    for v in vendas.values("venda__created_at__year", "venda__created_at__month").annotate(t=Sum(CUSTO)):
        mes((v["venda__created_at__year"], v["venda__created_at__month"]))["ven"] += d(v["t"])

    consumos = ItemConsumo.objects.filter(consumo__clinica=clinica, consumo__created_at__date__gte=f.inicio, consumo__created_at__date__lte=f.fim)

    for c in consumos.values("consumo__created_at__year", "consumo__created_at__month").annotate(t=Sum(CUSTO_CONSUMO)):
        mes((c["consumo__created_at__year"], c["consumo__created_at__month"]))["ins"] += d(c["t"])

    desp = Despesa.objects.filter(clinica=clinica, status=Despesa.PAGA, pago_em__gte=f.inicio, pago_em__lte=f.fim)

    if f.categorias:
        desp = desp.filter(categoria_id__in=f.categorias)

    for x in desp.values("pago_em__year", "pago_em__month").annotate(t=Sum("valor")):
        mes((x["pago_em__year"], x["pago_em__month"]))["des"] += d(x["t"])

    tot = {k: sum((m[k] for m in meses.values()), ZERO) for k in ("rec", "ven", "ins", "des")}
    lucro = tot["rec"] - tot["ven"] - tot["ins"] - tot["des"]
    margem = (lucro * 100 / tot["rec"]) if tot["rec"] > 0 else ZERO
    resumo = [
        ("Receita líquida", moeda(tot["rec"]), "neutro"),
        ("Custo dos produtos vendidos", moeda(tot["ven"]), "neutro"),
        ("Custo dos insumos usados", moeda(tot["ins"]), "neutro"),
        ("Despesas pagas", moeda(tot["des"]), "neutro"),
        ("Lucro", moeda(lucro), _tom(lucro)),
        ("Margem", f"{margem:.1f}%".replace(".", ","), _tom(lucro)),
    ]
    linhas = []

    for (ano, m), v in sorted(meses.items()):
        l = v["rec"] - v["ven"] - v["ins"] - v["des"]
        linhas.append([f"{m:02d}/{ano}", moeda(v["rec"]), moeda(v["ven"]), moeda(v["ins"]), moeda(v["des"]), moeda(l)])

    secoes = [_sec(f, "Por mês", [("Mês", "l", 1.2), ("Receita líq.", "r", 1.8), ("Prod. vendidos", "r", 1.8), ("Insumos", "r", 1.5), ("Despesas", "r", 1.6), ("Lucro", "r", 1.8)], linhas)]
    return "Relatório de lucro", resumo, secoes


def rel_clientes(clinica, f):
    hoje = timezone.localdate()
    cob = Cobranca.objects.filter(clinica=clinica, cliente__isnull=False, created_at__date__gte=f.inicio, created_at__date__lte=f.fim).exclude(status=Cobranca.CANCELADA)
    pag = Pagamento.objects.filter(clinica=clinica, status=Pagamento.CONFIRMADO, cobranca__cliente__isnull=False, data_pagamento__gte=f.inicio, data_pagamento__lte=f.fim)
    saldo = ExpressionWrapper(F("valor") - F("valor_pago"), output_field=DecimalField(max_digits=14, decimal_places=2))
    abertas = Parcela.objects.filter(cobranca__clinica=clinica, cobranca__cliente__isnull=False, cobranca__status__in=[Cobranca.ABERTA, Cobranca.PARCIAL], valor_pago__lt=F("valor"))

    if f.clientes:
        cob = cob.filter(cliente_id__in=f.clientes)
        pag = pag.filter(cobranca__cliente_id__in=f.clientes)
        abertas = abertas.filter(cobranca__cliente_id__in=f.clientes)

    if f.origens:
        cob = cob.filter(origem_tipo__in=f.origens)
        pag = pag.filter(cobranca__origem_tipo__in=f.origens)
        abertas = abertas.filter(cobranca__origem_tipo__in=f.origens)

    dados = defaultdict(lambda: {"fat": ZERO, "rec": ZERO, "aberto": ZERO, "atraso": ZERO})

    for r in cob.values("cliente_id").annotate(t=Sum("valor_total")):
        dados[r["cliente_id"]]["fat"] = d(r["t"])

    for r in pag.values("cobranca__cliente_id").annotate(t=Sum("valor")):
        dados[r["cobranca__cliente_id"]]["rec"] = d(r["t"])

    for r in abertas.values("cobranca__cliente_id").annotate(t=Sum(saldo)):
        dados[r["cobranca__cliente_id"]]["aberto"] = d(r["t"])

    for r in abertas.filter(vencimento__lt=hoje).values("cobranca__cliente_id").annotate(t=Sum(saldo)):
        dados[r["cobranca__cliente_id"]]["atraso"] = d(r["t"])

    nomes = _nome_cliente_map(list(dados))
    ordenados = sorted(dados.items(), key=lambda x: -(x[1]["fat"] + x[1]["rec"]))
    tot = {k: sum((v[k] for v in dados.values()), ZERO) for k in ("fat", "rec", "aberto", "atraso")}
    resumo = [
        ("Clientes", str(len(dados)), "neutro"),
        ("Faturado no período", moeda(tot["fat"]), "neutro"),
        ("Recebido no período", moeda(tot["rec"]), "neutro"),
        ("Em aberto hoje", moeda(tot["aberto"]), "neutro"),
        ("Em atraso hoje", moeda(tot["atraso"]), "negativo" if tot["atraso"] > 0 else "neutro"),
    ]
    secoes = [_sec(f, "Por cliente", [("Cliente", "l", 3), ("Faturado", "r", 1.7), ("Recebido", "r", 1.7), ("Em aberto", "r", 1.7), ("Em atraso", "r", 1.7)],
                   [[nomes.get(k, "-"), moeda(v["fat"]), moeda(v["rec"]), moeda(v["aberto"]), moeda(v["atraso"])] for k, v in ordenados],
                   "Em aberto e em atraso mostram a situação de hoje; faturado e recebido seguem o período.")]
    return "Relatório por cliente", resumo, secoes


def rel_colaboradores(clinica, f):
    qs = _procedimentos(clinica, f)
    itens = list(qs[:5000])
    custos = _custo_por_procedimento([p.pk for p in itens])
    dados = defaultdict(lambda: {"nome": "", "n": 0, "fat": ZERO, "cus": ZERO, "ven": ZERO})

    for p in itens:
        x = dados[p.profissional_id]
        x["nome"] = p.profissional_nome
        x["n"] += 1
        x["fat"] += p.valor
        x["cus"] += custos[p.pk]

    vendas = ItemVenda.objects.filter(venda__clinica=clinica, venda__cancelada=False, venda__vendedor__isnull=False, venda__created_at__date__gte=f.inicio, venda__created_at__date__lte=f.fim)

    if f.profissionais:
        vendas = vendas.filter(venda__vendedor_id__in=f.profissionais)

    for r in vendas.values("venda__vendedor_id", "venda__vendedor__usuario__nome_completo").annotate(t=Sum("total")):
        x = dados[r["venda__vendedor_id"]]
        x["nome"] = x["nome"] or r["venda__vendedor__usuario__nome_completo"]
        x["ven"] = d(r["t"])

    ordenados = sorted(dados.values(), key=lambda x: -(x["fat"] + x["ven"]))
    tot_fat = sum((x["fat"] for x in ordenados), ZERO)
    tot_ven = sum((x["ven"] for x in ordenados), ZERO)
    tot_cus = sum((x["cus"] for x in ordenados), ZERO)
    resumo = [
        ("Colaboradores", str(len(ordenados)), "neutro"),
        ("Faturado em atendimentos", moeda(tot_fat), "neutro"),
        ("Vendas de produtos", moeda(tot_ven), "neutro"),
        ("Margem dos atendimentos", moeda(tot_fat - tot_cus), _tom(tot_fat - tot_cus)),
    ]
    secoes = [_sec(f, "Por colaborador", [("Colaborador", "l", 3), ("Atend.", "r", 0.9), ("Faturado", "r", 1.7), ("Insumos", "r", 1.5), ("Margem", "r", 1.7), ("Vendas", "r", 1.6)],
                   [[x["nome"], str(x["n"]), moeda(x["fat"]), moeda(x["cus"]), moeda(x["fat"] - x["cus"]), moeda(x["ven"])] for x in ordenados])]
    return "Relatório por colaborador", resumo, secoes


RELATORIOS = {
    "receitas": (rel_receitas, True),
    "pendencias": (rel_pendencias, False),
    "clientes": (rel_clientes, True),
    "atendimentos": (rel_atendimentos, True),
    "colaboradores": (rel_colaboradores, True),
    "produtos": (rel_produtos, True),
    "estoque": (rel_estoque, True),
    "consumo": (rel_consumo, True),
    "despesas": (rel_despesas, True),
    "lucro": (rel_lucro, True),
}

LIBERADOS_SECRETARIO = {"receitas", "pendencias", "clientes"}

ROTULOS = {
    "receitas": "Receitas recebidas",
    "pendencias": "Pendências e atrasos",
    "clientes": "Por cliente",
    "atendimentos": "Atendimentos",
    "colaboradores": "Por colaborador",
    "produtos": "Vendas de produtos",
    "estoque": "Estoque",
    "consumo": "Consumo de insumos",
    "despesas": "Despesas",
    "lucro": "Lucro",
}


def gerar_relatorio(clinica, tipo, params, usuario_nome, limite=400):
    if tipo not in RELATORIOS:
        raise RegraGestaoError("Relatório inexistente.")

    construtor, periodo_obrigatorio = RELATORIOS[tipo]
    f = ler_filtros(clinica, params, periodo_obrigatorio, limite)
    titulo, resumo, secoes = construtor(clinica, f)
    agora = data_hora_br(timezone.now())

    if f.inicio and f.fim:
        periodo = f"{data_br(f.inicio)} a {data_br(f.fim)}"
    elif f.inicio:
        periodo = f"a partir de {data_br(f.inicio)}"
    elif f.fim:
        periodo = f"até {data_br(f.fim)}"
    else:
        periodo = "Todos os vencimentos em aberto"

    filtros = " | ".join(f.descricao)[:110]
    rodape = "Valores recebidos consideram a data de cada pagamento. Pagamentos estornados e cobranças canceladas não entram nos totais."

    if tipo == "lucro":
        rodape += " Compras de estoque não são despesas: o custo entra quando o produto é vendido ou usado em atendimento."

    rodape += f" Gerado em {agora} por {usuario_nome}."
    return {
        "tipo": tipo,
        "titulo": titulo,
        "clinica": clinica.nome_fantasia or clinica.razao_social,
        "cliente": filtros,
        "rotulo_cliente": "Filtros",
        "periodo": periodo,
        "gerado_por": usuario_nome,
        "gerado_em": agora,
        "resumo": resumo,
        "secoes": [s for s in secoes if s["linhas"]],
        "rodape": rodape,
    }
