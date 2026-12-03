CATALOGO_TELAS = [
    {
        "rota": "/app/dashboard",
        "titulo": "Dashboard",
        "roles": ["ADMIN", "SECRETARIO", "PROFISSIONAL"],
        "descricao": "Visão geral dos indicadores e resumo do dia na clínica.",
        "instrucoes": "Acompanhe os indicadores resumidos do dia nos cards iniciais.",
        "campos": {},
    },
    {
        "rota": "/app/agenda",
        "titulo": "Agenda",
        "roles": ["ADMIN", "SECRETARIO", "PROFISSIONAL"],
        "descricao": "Calendário de agendamentos, confirmações, conclusões, reagendamentos e faltas.",
        "instrucoes": (
            "Clique em um horário livre no calendário ou no botão de novo agendamento para marcar. "
            "Clique sobre um agendamento existente para confirmar, concluir atendimento, reagendar ou registrar falta."
        ),
        "campos": {
            "novo_agendamento": "novo|agendar|adicionar",
            "filtro_profissional": "profissional|filtro",
        },
    },
    {
        "rota": "/app/atendimentos",
        "titulo": "Atendimentos",
        "roles": ["ADMIN", "SECRETARIO", "PROFISSIONAL"],
        "descricao": "Histórico e acompanhamento de atendimentos e procedimentos realizados.",
        "instrucoes": "Filtre por data, cliente ou status para consultar atendimentos e procedimentos.",
        "campos": {},
    },
    {
        "rota": "/app/clientes",
        "titulo": "Clientes",
        "roles": ["ADMIN", "SECRETARIO"],
        "descricao": "Cadastro, busca, edição e histórico de clientes da clínica.",
        "instrucoes": (
            "Clique no botão de novo cliente, preencha CPF (11 dígitos), nome completo, data de nascimento e telefone, e salve. "
            "Para consultar histórico ou pacotes de alguém, use a busca por nome ou CPF."
        ),
        "campos": {
            "novo_cliente": "novo|cadastrar|adicionar",
            "busca_cliente": "buscar|pesquisar|cpf",
        },
    },
    {
        "rota": "/app/pacotes-procedimentos",
        "titulo": "Pacotes e Procedimentos",
        "roles": ["ADMIN", "SECRETARIO"],
        "descricao": "Cadastro de serviços (preço e duração), modelos de pacote e venda de pacotes para clientes.",
        "instrucoes": (
            "Na aba de Serviços, cadastre procedimentos com preço e duração em minutos. "
            "Na aba de Pacotes, crie modelos ou vincule um pacote ativo a um cliente."
        ),
        "campos": {
            "servicos": "serviço|servico|procedimento",
            "pacotes": "pacote|modelo",
        },
    },
    {
        "rota": "/app/colaboradores",
        "titulo": "Colaboradores",
        "roles": ["ADMIN", "SECRETARIO"],
        "descricao": "Cadastro da equipe, definição de cargos (ADMIN, SECRETARIO, PROFISSIONAL), especialidades e código de primeiro acesso.",
        "instrucoes": (
            "Clique para adicionar colaborador, informe CPF, nome, cargo (role) e especialidades. "
            "Depois gere o código de primeiro acesso para o colaborador criar a própria senha."
        ),
        "campos": {
            "novo_colaborador": "novo|cadastrar|colaborador",
            "primeiro_acesso": "código|primeiro acesso",
        },
    },
    {
        "rota": "/app/estoque",
        "titulo": "Estoque",
        "roles": ["ADMIN", "SECRETARIO"],
        "descricao": "Controle de insumos, produtos e movimentações de estoque da clínica.",
        "instrucoes": "Consulte saldos disponíveis e registre entradas ou saídas de materiais.",
        "campos": {},
    },
    {
        "rota": "/app/financeiro",
        "titulo": "Financeiro",
        "roles": ["ADMIN"],
        "descricao": "Faturamento, receitas de procedimentos realizados e pacotes adquiridos.",
        "instrucoes": "Selecione o período desejado para acompanhar faturamento por serviço e atendimentos.",
        "campos": {},
    },
    {
        "rota": "/app/configuracoes-clinica",
        "titulo": "Configurações da Clínica",
        "roles": ["ADMIN"],
        "descricao": "Dados cadastrais da clínica (nome fantasia, razão social, CNPJ, telefone, endereço), especialidades e regra de edição de agenda pelos profissionais.",
        "instrucoes": (
            "Edite os dados cadastrais da clínica, gerencie especialidades ou marque a opção "
            "'Profissionais podem editar agenda' e clique em salvar."
        ),
        "campos": {
            "profissionais_podem_editar_agenda": "editar agenda|profissionais",
            "dados_clinica": "nome fantasia|telefone|endereço|endereco",
            "especialidades": "especialidade",
        },
    },
    {
        "rota": "/app/meu-perfil",
        "titulo": "Meu Perfil",
        "roles": ["ADMIN", "SECRETARIO", "PROFISSIONAL"],
        "descricao": "Dados pessoais do usuário logado (nome, telefone, nascimento) e alteração de senha.",
        "instrucoes": "Atualize seus dados pessoais ou informe sua senha atual e a nova senha (mínimo 8 caracteres).",
        "campos": {
            "alterar_senha": "senha|alterar senha",
            "dados_pessoais": "telefone|nome",
        },
    },
]

REGRAS_NEGOCIO_E_ERROS = """
CONHECIMENTO DO SISTEMA ONECLINIC (USE PARA EXPLICAR DÚVIDAS E ERROS):
- Permissões por Role:
  * ADMIN: Acesso total (Agenda, Atendimentos, Clientes, Estoque, Financeiro, Colaboradores, Pacotes/Procedimentos, Configurações da Clínica e Meu Perfil).
  * SECRETARIO: Acesso operacional (Agenda, Atendimentos, Clientes, Estoque, Colaboradores, Pacotes/Procedimentos e Meu Perfil). Não acessa Financeiro nem Configurações da Clínica.
  * PROFISSIONAL: Acesso clínico (Dashboard, Agenda, Atendimentos e Meu Perfil). Só edita agenda se 'clinica.profissionais_podem_editar_agenda' E 'colaborador.pode_editar_agenda' estiverem ativos.
- Motivos comuns de erro no sistema:
  * Conflito de horário na Agenda: O banco impede dois agendamentos CONFIRMADOS sobrepostos para o mesmo profissional ou para o mesmo cliente.
  * Horário inválido: A hora de término precisa ser maior que a hora de início.
  * Tentativa de excluir registro: Agendamentos, pacotes, sessões e procedimentos realizados não podem ser excluídos fisicamente por auditoria. Agendamentos devem ser CANCELADOS; procedimentos realizados devem ser ESTORNADOS (após estornados, tornam-se imutáveis).
  * Pacote duplicado: Um cliente não pode ter dois pacotes ATIVOS do mesmo modelo simultaneamente.
  * Sessões de pacote: Só sessões DISPONÍVEIS podem ser agendadas; sessões PERDIDAS ou CANCELADAS são finais e não voltam.
  * Login e Primeiro Acesso: O login exige CPF válido (11 dígitos). Novos colaboradores precisam ativar a conta em 'Primeiro Acesso' usando CPF + código gerado em Colaboradores + senha de no mínimo 8 caracteres.
"""


def obter_telas_permitidas(role: str) -> list[dict]:
    return [tela for tela in CATALOGO_TELAS if role in tela["roles"]]