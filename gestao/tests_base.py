from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Agendamento, Cliente, Clinica, Colaborador, Role, Servico, Usuario

from .models_estoque import Produto
from .models_financeiro import ContaFinanceira, FormaPagamento


class BaseGestao(TestCase):
    def novo_usuario(self, cpf, nome):
        return Usuario.objects.create_user(
            cpf=cpf,
            nome_completo=nome,
            data_nascimento="1990-01-01",
            password="Teste!Senha2026",
        )

    def setUp(self):
        cache.clear()
        self.clinica = Clinica.objects.create(
            cnpj="11444777000161",
            razao_social="Clínica Teste LTDA",
            nome_fantasia="Clínica Teste",
            telefone="47999999999",
        )
        self.u_admin = self.novo_usuario("11144477735", "Admin Teste")
        self.u_sec = self.novo_usuario("22255588846", "Secretaria Teste")
        self.u_prof = self.novo_usuario("33366699957", "Profissional Teste")
        self.u_cli = self.novo_usuario("44477700083", "Cliente Teste")
        self.admin = Colaborador.objects.create(
            usuario=self.u_admin, clinica=self.clinica,
            role=Role.objects.get_or_create(nome=Role.ADMIN)[0],
        )
        self.sec = Colaborador.objects.create(
            usuario=self.u_sec, clinica=self.clinica,
            role=Role.objects.get_or_create(nome=Role.SECRETARIO)[0],
        )
        self.prof = Colaborador.objects.create(
            usuario=self.u_prof, clinica=self.clinica,
            role=Role.objects.get_or_create(nome=Role.PROFISSIONAL)[0],
        )
        self.cliente = Cliente.objects.create(
            usuario=self.u_cli, clinica=self.clinica, telefone="47999999999"
        )
        self.servico = Servico.objects.create(
            clinica=self.clinica, nome="Limpeza de pele", preco="100.00",
            duracao_padrao_minutos=30,
        )
        self.conta = ContaFinanceira.objects.get(clinica=self.clinica, nome="Caixa")
        self.pix = FormaPagamento.objects.get(clinica=self.clinica, nome="PIX")
        self.credito = FormaPagamento.objects.get(clinica=self.clinica, nome="Cartão de crédito")

    def produto(self, nome="Ácido", tipo=Produto.AMBOS, preco="50.00", **extra):
        return Produto.objects.create(
            clinica=self.clinica, nome=nome, tipo=tipo, unidade="UN",
            preco_venda=preco if tipo != Produto.USO else None, **extra
        )

    def api(self, usuario):
        c = APIClient()
        c.force_authenticate(usuario)
        c.defaults["HTTP_X_CLINICA_ID"] = str(self.clinica.pk)
        return c

    def agendamento(self):
        inicio = timezone.now() - timedelta(hours=2)
        return Agendamento.objects.create(
            clinica=self.clinica, cliente=self.cliente, profissional=self.prof,
            servico=self.servico, data_hora_inicio=inicio,
            data_hora_fim=inicio + timedelta(minutes=30), status="CONFIRMADO",
        )
