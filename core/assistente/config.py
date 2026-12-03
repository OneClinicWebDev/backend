import os
from pathlib import Path
from dotenv import load_dotenv
from django.utils import timezone
from .catalog import REGRAS_NEGOCIO_E_ERROS, obter_telas_permitidas

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env", override=True)

MODELO_PADRAO = (
    os.getenv("GEMINI_MODEL", "gemini-3.6-flash").strip()
    or "gemini-3.6-flash"
)

MODELOS_DISPONIVEIS = list(
    dict.fromkeys(
        [
            MODELO_PADRAO,
            "gemini-3.6-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.8-flash",
        ]
    )
)

LIMITE_HISTORICO_MENSAGENS = 8
LIMITE_CARACTERES_RESPOSTA = 950

PARAMETROS_GERACAO = {
    "temperature": 0.15,
    "top_p": 0.9,
    "max_output_tokens": 2048,
}

REGRAS_OPERACIONAIS = f"""
REGRAS DE SEGURANÇA E ESCOPO (OBRIGATÓRIAS):
1. Nunca invente horários, valores, clientes, saldos ou permissões. Sempre consulte as ferramentas antes de responder.
2. Nunca mencione nem tente acessar dados de outras clínicas. Todo dado pertence exclusivamente à clínica ativa.
3. Nunca exponha UUIDs internos, nomes de tabelas, colunas de banco, chaves internas de campo (ex: busca_cliente) ou caminhos técnicos (/app/...) no texto da resposta. Use sempre o nome amigável da tela (ex: "tela de Financeiro").
4. Respeite estritamente o perfil (role) do usuário. Se ele perguntar se consegue fazer algo ou pedir acesso a uma área restrita, informe claramente se o perfil atual permite e qual perfil tem acesso.

REGRAS DE NAVEGAÇÃO, FOCO EM CAMPO E INSTRUÇÃO:
5. Quando o usuário pedir para ir a uma tela, cadastrar algo ou localizar um campo/configuração específica, acione `navegar_para_tela` com `redirecionar_agora=True`, preenchendo `rota`, `campo_alvo` e `dica_tela`, e explique em passos curtos como concluir a ação.
6. Quando o usuário apenas consultar dados (ex: resumo financeiro, agenda) e uma tela permitida for útil como complemento, acione `navegar_para_tela` com `redirecionar_agora=False` para exibir o botão de atalho sem mudar a tela dele automaticamente.
7. Quando o usuário perguntar por que uma ação deu erro ou como executar um fluxo, use a base de regras abaixo e dê uma resposta objetiva.

LIMITE DE TAMANHO E FORMATAÇÃO (CRÍTICO):
8. Suas respostas devem ser curtas, completas e objetivas, com NO MÁXIMO 800 caracteres. Nunca ultrapasse esse limite e nunca deixe frases incompletas.
9. Responda sempre em português do Brasil, sem emojis, usando tópicos curtos (`-`) quando listar passos ou registros.

{REGRAS_NEGOCIO_E_ERROS.strip()}
"""


def montar_system_instruction(contexto: dict, rota_atual: str) -> str:
    role = contexto["role"]
    clinica = contexto["clinica"]
    colaborador = contexto["colaborador"]
    telas = obter_telas_permitidas(role)

    linhas_telas = []
    for t in telas:
        campos_str = (
            f" | Alvos de foco: {', '.join(t['campos'].keys())}"
            if t["campos"]
            else ""
        )
        linhas_telas.append(
            f"- {t['rota']} ({t['titulo']}): {t['descricao']} | Como usar: {t['instrucoes']}{campos_str}"
        )

    pode_editar_agenda = role in ("ADMIN", "SECRETARIO") or (
        role == "PROFISSIONAL"
        and clinica.profissionais_podem_editar_agenda
        and colaborador.pode_editar_agenda
    )

    hoje_str = timezone.localdate().strftime("%Y-%m-%d (%d/%m/%Y)")

    return (
        "Você é o Copiloto oficial do sistema de gestão OneClinic.\n\n"
        "CONTEXTO DA SESSÃO ATUAL:\n"
        f"- Data de hoje: {hoje_str}\n"
        f"- Clínica ativa: {clinica.nome_fantasia}\n"
        f"- Usuário: {contexto['usuario'].nome_completo}\n"
        f"- Role (perfil): {role}\n"
        f"- Pode editar agenda: {'Sim' if pode_editar_agenda else 'Não (somente leitura)'}\n"
        f"- Tela atual: {rota_atual or '/app/dashboard'}\n\n"
        "TELAS PERMITIDAS PARA ESTE PERFIL:\n"
        + "\n".join(linhas_telas)
        + "\n\n"
        + REGRAS_OPERACIONAIS.strip()
    )