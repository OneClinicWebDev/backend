from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views_auth import (
    AlterarSenhaView,
    LoginView,
    LogoutView,
    MeView,
    PerfilView,
)
from .views_cadastro import CadastroClinicaView
from .views_primeiro_acesso import PrimeiroAcessoView
from .views_cliente import ClienteViewSet
from .views_colaborador import ColaboradorViewSet
from .views_servico import ServicoViewSet
from .views_agendamento import AgendamentoViewSet
from .views_pacote import PacoteViewSet
from .views_clinica import ClinicaViewSet
from .views_modelo_pacote import ModeloPacoteViewSet
from .views_categoria import CategoriaViewSet
from .views_auditoria import AuditoriaViewSet
from core.assistente.views import AssistenteChatView

router = DefaultRouter()
router.register(r"clinica", ClinicaViewSet, basename="clinica")
router.register(r"clientes", ClienteViewSet, basename="cliente")
router.register(r"colaboradores", ColaboradorViewSet, basename="colaborador")
router.register(r"auditoria", AuditoriaViewSet, basename="auditoria")
router.register(r"categorias", CategoriaViewSet, basename="categoria")
router.register(r"servicos", ServicoViewSet, basename="servico")
router.register(r"modelos-pacote", ModeloPacoteViewSet, basename="modelo-pacote")
router.register(r"agendamentos", AgendamentoViewSet, basename="agendamento")
router.register(r"pacotes", PacoteViewSet, basename="pacote")

urlpatterns = [
    path('auth/login/', LoginView.as_view(), name='login'),
    path("auth/logout/", LogoutView.as_view(), name="logout"),
    path("auth/me/", MeView.as_view(), name="me"),
    path("auth/perfil/", PerfilView.as_view(), name="perfil"),
    path("auth/alterar-senha/", AlterarSenhaView.as_view(), name="alterar_senha"),
    path('auth/criar-clinica/', CadastroClinicaView.as_view(), name='criar_clinica'),
    path("auth/primeiro-acesso/", PrimeiroAcessoView.as_view(), name="primeiro_acesso"),
    path('', include(router.urls)),
    path("assistente/chat/", AssistenteChatView.as_view(), name="assistente_chat"),
]