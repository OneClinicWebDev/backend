import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from django.db.models import Count, Q, Sum
from django.utils import timezone

from core.models import (
    Agendamento,
    Cliente,
    Colaborador,
    Especialidade,
    ModeloPacote,
    Pacote,
    ProcedimentoRealizado,
    Servico,
)
from .catalog import obter_telas_permitidas

logger = logging.getLogger(__name__)


def _parse_data_iso(valor: str, padrao: date) -> date:
    if not valor:
        return padrao
    try:
        return datetime.strptime(valor.strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return padrao


def _decimal_str(valor) -> str:
    if valor is None:
        return "0.00"
    if isinstance(valor, Decimal):
        return f"{valor:.2f}"
    return str(valor)


def construir_tools_para_contexto(contexto: dict) -> tuple[list, dict]:
    clinica = contexto["clinica"]
    colaborador = contexto["colaborador"]
    role = contexto["role"]
    telas_permitidas = obter_telas_permitidas(role)
    rotas_map = {t["rota"]: t for t in telas_permitidas}
    estado_acao = {"acao": None}

    def consultar_dados_clinica() -> dict:
        """Consulta dados cadastrais, especialidades e regras ativas da clínica atual."""
        try:
            especialidades = list(
                Especialidade.objects.filter(clinica=clinica).values_list(
                    "nome", flat=True
                )
            )
            dados = {
                "nome_fantasia": clinica.nome_fantasia,
                "telefone": clinica.telefone,
                "endereco": clinica.endereco or "Não informado",
                "profissionais_podem_editar_agenda": clinica.profissionais_podem_editar_agenda,
                "especialidades": especialidades,
            }
            if role == "ADMIN":
                dados["razao_social"] = clinica.razao_social
                dados["cnpj"] = clinica.cnpj
            return dados
        except Exception:
            logger.exception("Erro ao consultar dados da clínica no assistente.")
            return {"erro": "Não foi possível consultar os dados da clínica agora."}

    def consultar_agenda(
        data_inicio_iso: str = "",
        data_fim_iso: str = "",
        status: str = "",
        nome_cliente: str = "",
        proximos_dias: int = 0,
    ) -> dict:
        """Consulta agendamentos da clínica por período, status ou nome do cliente. Para PROFISSIONAL, retorna apenas os próprios atendimentos."""
        try:
            hoje = timezone.localdate()

            if data_inicio_iso.strip():
                inicio = _parse_data_iso(data_inicio_iso, hoje)
                fim = _parse_data_iso(data_fim_iso, inicio)
            elif proximos_dias and proximos_dias > 0:
                inicio = hoje
                fim = hoje + timedelta(days=min(proximos_dias, 60))
            elif nome_cliente.strip():
                inicio = hoje - timedelta(days=30)
                fim = hoje + timedelta(days=60)
            else:
                inicio = hoje
                fim = hoje

            qs = Agendamento.objects.select_related(
                "cliente__usuario",
                "profissional__usuario",
                "servico",
            ).filter(
                clinica=clinica,
                data_hora_inicio__date__range=(inicio, fim),
            )

            if role == "PROFISSIONAL":
                qs = qs.filter(profissional=colaborador)

            if status.strip():
                qs = qs.filter(status=status.upper().strip())

            if nome_cliente.strip():
                qs = qs.filter(
                    cliente__usuario__nome_completo__icontains=nome_cliente.strip()
                )

            itens = []
            for ag in qs.order_by("data_hora_inicio")[:20]:
                dt_ini = timezone.localtime(ag.data_hora_inicio)
                dt_fim = timezone.localtime(ag.data_hora_fim)
                itens.append(
                    {
                        "data": dt_ini.strftime("%d/%m/%Y"),
                        "horario": f"{dt_ini.strftime('%H:%M')} - {dt_fim.strftime('%H:%M')}",
                        "cliente": ag.cliente.usuario.nome_completo,
                        "profissional": ag.profissional.usuario.nome_completo,
                        "servico": ag.servico.nome,
                        "status": ag.status,
                        "resultado": ag.resultado,
                    }
                )

            return {
                "periodo": f"{inicio.strftime('%d/%m/%Y')} a {fim.strftime('%d/%m/%Y')}",
                "total": len(itens),
                "agendamentos": itens,
            }
        except Exception:
            logger.exception("Erro ao consultar agenda no assistente.")
            return {"erro": "Não foi possível consultar a agenda no momento."}

    def consultar_clientes(termo_busca: str = "") -> dict:
        """Lista clientes cadastrados ou busca por nome/CPF, incluindo pacotes ativos e saldo de sessões."""
        try:
            termo = (termo_busca or "").strip()
            base_qs = Cliente.objects.select_related("usuario").filter(
                clinica=clinica
            )

            total_ativos = base_qs.filter(status_cadastro=Cliente.ATIVO).count()

            if termo:
                cpf_limpo = "".join(ch for ch in termo if ch.isdigit())
                filtro = Q(usuario__nome_completo__icontains=termo)
                if cpf_limpo:
                    filtro |= Q(usuario__cpf__icontains=cpf_limpo)
                clientes = base_qs.filter(filtro).order_by(
                    "usuario__nome_completo"
                )[:10]
            else:
                clientes = base_qs.filter(
                    status_cadastro=Cliente.ATIVO
                ).order_by("-created_at")[:10]

            resultado = []
            for cli in clientes:
                pacotes = Pacote.objects.select_related(
                    "servico", "modelo"
                ).filter(
                    clinica=clinica,
                    cliente=cli,
                    status=Pacote.ATIVO,
                )
                lista_pacotes = [
                    {
                        "nome": pac.modelo.nome if pac.modelo else pac.servico.nome,
                        "servico": pac.servico.nome,
                        "sessoes_totais": pac.quantidade_sessoes,
                        "saldo_sessoes": pac.saldo_sessoes,
                    }
                    for pac in pacotes
                ]
                resultado.append(
                    {
                        "nome": cli.usuario.nome_completo,
                        "telefone": cli.telefone,
                        "status_cadastro": cli.status_cadastro,
                        "pacotes_ativos": lista_pacotes,
                    }
                )

            return {
                "total_clientes_ativos": total_ativos,
                "clientes": resultado,
            }
        except Exception:
            logger.exception("Erro ao consultar clientes no assistente.")
            return {"erro": "Não foi possível consultar os clientes no momento."}

    def consultar_servicos_e_pacotes_catalogo(termo: str = "") -> dict:
        """Lista serviços ativos (preço e duração) e modelos de pacote disponíveis na clínica."""
        try:
            servicos_qs = Servico.objects.filter(clinica=clinica, ativo=True)
            modelos_qs = ModeloPacote.objects.select_related("servico").filter(
                clinica=clinica, ativo=True
            )

            if termo.strip():
                t = termo.strip()
                servicos_qs = servicos_qs.filter(
                    Q(nome__icontains=t) | Q(categoria__icontains=t)
                )
                modelos_qs = modelos_qs.filter(
                    Q(nome__icontains=t) | Q(servico__nome__icontains=t)
                )

            return {
                "servicos": [
                    {
                        "nome": s.nome,
                        "preco": _decimal_str(s.preco),
                        "duracao_minutos": s.duracao_padrao_minutos,
                        "categoria": s.categoria,
                    }
                    for s in servicos_qs[:20]
                ],
                "modelos_pacote": [
                    {
                        "nome": m.nome,
                        "servico": m.servico.nome,
                        "quantidade_sessoes": m.quantidade_sessoes,
                        "valor_total": _decimal_str(m.valor_total),
                    }
                    for m in modelos_qs[:15]
                ],
            }
        except Exception:
            logger.exception("Erro ao consultar catálogo no assistente.")
            return {"erro": "Não foi possível consultar serviços e pacotes agora."}

    def consultar_equipe() -> dict:
        """Lista os colaboradores ativos da clínica, seus cargos e especialidades."""
        try:
            membros = (
                Colaborador.objects.select_related("usuario", "role")
                .prefetch_related("especialidades")
                .filter(clinica=clinica, ativo=True)
            )
            return {
                "colaboradores": [
                    {
                        "nome": c.usuario.nome_completo,
                        "role": c.role.nome,
                        "pode_editar_agenda": c.pode_editar_agenda,
                        "especialidades": [e.nome for e in c.especialidades.all()],
                    }
                    for c in membros
                ]
            }
        except Exception:
            logger.exception("Erro ao consultar equipe no assistente.")
            return {"erro": "Não foi possível consultar a equipe no momento."}

    def consultar_resumo_financeiro(
        data_inicio_iso: str = "",
        data_fim_iso: str = "",
    ) -> dict:
        """Consulta faturamento de procedimentos realizados e pacotes no período (somente ADMIN)."""
        try:
            hoje = timezone.localdate()
            inicio_mes = hoje.replace(day=1)
            inicio = _parse_data_iso(data_inicio_iso, inicio_mes)
            fim = _parse_data_iso(data_fim_iso, hoje)

            procs = ProcedimentoRealizado.objects.filter(
                clinica=clinica,
                status=ProcedimentoRealizado.REALIZADO,
                realizado_em__date__range=(inicio, fim),
            )
            agg_procs = procs.aggregate(
                total_valor=Sum("valor"),
                qtd=Count("id"),
            )

            por_servico = list(
                procs.values("servico_nome")
                .annotate(total=Sum("valor"), quantidade=Count("id"))
                .order_by("-total")[:8]
            )
            for item in por_servico:
                item["total"] = _decimal_str(item["total"])

            pacotes_vendidos = (
                Pacote.objects.filter(
                    clinica=clinica,
                    created_at__date__range=(inicio, fim),
                )
                .exclude(status=Pacote.CANCELADO)
                .aggregate(total_valor=Sum("valor_total"), qtd=Count("id"))
            )

            return {
                "periodo": f"{inicio.strftime('%d/%m/%Y')} a {fim.strftime('%d/%m/%Y')}",
                "procedimentos_realizados": {
                    "quantidade": agg_procs["qtd"] or 0,
                    "valor_total": _decimal_str(agg_procs["total_valor"]),
                    "top_servicos": por_servico,
                },
                "pacotes_adquiridos": {
                    "quantidade": pacotes_vendidos["qtd"] or 0,
                    "valor_total": _decimal_str(pacotes_vendidos["total_valor"]),
                },
            }
        except Exception:
            logger.exception("Erro ao consultar financeiro no assistente.")
            return {"erro": "Não foi possível consultar o resumo financeiro agora."}

    def navegar_para_tela(
        rota: str,
        campo_alvo: str = "",
        dica_tela: str = "",
        redirecionar_agora: bool = True,
    ) -> dict:
        """Encaminha o usuário para uma tela permitida ou gera um botão de atalho para ela."""
        try:
            rota_limpa = str(rota or "").strip()
            tela = rotas_map.get(rota_limpa)

            if not tela:
                return {
                    "sucesso": False,
                    "erro": "Tela não permitida para o perfil atual.",
                    "rotas_disponiveis": list(rotas_map.keys()),
                }

            chave_campo = str(campo_alvo or "").strip()
            seletor_busca = tela["campos"].get(chave_campo, chave_campo)
            dica_limpa = str(dica_tela or "").strip()

            if isinstance(redirecionar_agora, str):
                auto = redirecionar_agora.strip().lower() not in (
                    "false",
                    "0",
                    "nao",
                    "não",
                    "",
                )
            else:
                auto = bool(redirecionar_agora)

            query = {}
            if seletor_busca:
                query["foco"] = seletor_busca
            if dica_limpa:
                query["dica"] = dica_limpa[:160]

            estado_acao["acao"] = {
                "tipo": "NAVEGAR",
                "rota": tela["rota"],
                "titulo": tela["titulo"],
                "auto": auto,
                "query": query,
            }
            return {
                "sucesso": True,
                "rota_destino": tela["rota"],
                "titulo": tela["titulo"],
                "redirecionamento_automatico": auto,
                "instrucoes_tela": tela["instrucoes"],
            }
        except Exception:
            logger.exception("Erro ao preparar navegação no assistente.")
            return {"sucesso": False, "erro": "Não foi possível abrir a tela agora."}

    tools = [
        consultar_dados_clinica,
        consultar_agenda,
        consultar_servicos_e_pacotes_catalogo,
        navegar_para_tela,
    ]

    if role in ("ADMIN", "SECRETARIO"):
        tools.extend([consultar_clientes, consultar_equipe])

    if role == "ADMIN":
        tools.append(consultar_resumo_financeiro)

    return tools, estado_acao