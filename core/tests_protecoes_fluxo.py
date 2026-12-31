from datetime import timedelta

from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import (
    Agendamento,
    Cliente,
    Clinica,
    Colaborador,
    ModeloPacote,
    Pacote,
    Role,
    Servico,
    Usuario,
)


class BaseFluxo(APITestCase):
    def setUp(self):
        admin = Usuario.objects.create_user(
            cpf="52998224725",
            nome_completo="Administrador Teste",
            data_nascimento="1990-01-01",
            password="SenhaForte123",
        )
        usuario_cliente = Usuario.objects.create_user(
            cpf="11144477735",
            nome_completo="Cliente Teste",
            data_nascimento="1995-01-01",
            password="SenhaForte123",
        )
        self.clinica = Clinica.objects.create(
            cnpj="48545800000100",
            razao_social="Clínica Teste LTDA",
            nome_fantasia="Clínica Teste",
            telefone="47999999999",
        )
        role = Role.objects.get_or_create(nome=Role.ADMIN)[0]
        self.admin = Colaborador.objects.create(
            usuario=admin, clinica=self.clinica, role=role, ativo=True
        )
        self.cliente = Cliente.objects.create(
            usuario=usuario_cliente, clinica=self.clinica, telefone="47999999999"
        )
        self.servico = Servico.objects.create(
            clinica=self.clinica,
            nome="Limpeza",
            duracao_padrao_minutos=60,
            ativo=True,
        )
        self.client.force_authenticate(user=admin)
        self.client.credentials(HTTP_X_CLINICA_ID=str(self.clinica.id))

    def agendar_futuro(self):
        inicio = timezone.now() + timedelta(days=2)
        return Agendamento.objects.create(
            clinica=self.clinica,
            cliente=self.cliente,
            profissional=self.admin,
            servico=self.servico,
            data_hora_inicio=inicio,
            data_hora_fim=inicio + timedelta(minutes=60),
            status=Agendamento.CONFIRMADO,
        )

    def pacote(self, modelo=None):
        return Pacote.objects.create(
            clinica=self.clinica,
            cliente=self.cliente,
            servico=self.servico,
            modelo=modelo,
            quantidade_sessoes=3,
            valor_total="300.00",
        )

class ProtecoesFluxoTest(BaseFluxo):
    def test_servico_com_agenda_futura_nao_desativa(self):
        agendamento = self.agendar_futuro()
        r = self.client.delete(f"/api/servicos/{self.servico.id}/")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("agendamentos futuros", r.data["detail"])
        self.servico.refresh_from_db()
        self.assertTrue(self.servico.ativo)
        agendamento.status = Agendamento.CANCELADO
        agendamento.save()
        r = self.client.delete(f"/api/servicos/{self.servico.id}/")
        self.assertEqual(r.status_code, status.HTTP_204_NO_CONTENT)

    def test_servico_com_pacote_ativo_nao_desativa(self):
        pacote = self.pacote()
        r = self.client.delete(f"/api/servicos/{self.servico.id}/")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("pacotes ativos", r.data["detail"])
        pacote.status = Pacote.CANCELADO
        pacote.save()
        r = self.client.delete(f"/api/servicos/{self.servico.id}/")
        self.assertEqual(r.status_code, status.HTTP_204_NO_CONTENT)

    def test_modelo_com_pacote_ativo_nao_desativa(self):
        modelo = ModeloPacote.objects.create(
            clinica=self.clinica,
            servico=self.servico,
            nome="Combo",
            quantidade_sessoes=3,
            valor_total="300.00",
        )
        pacote = self.pacote(modelo)
        r = self.client.delete(f"/api/modelos-pacote/{modelo.id}/")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("pacotes ativos", r.data["detail"])
        pacote.status = Pacote.CONCLUIDO
        pacote.save()
        r = self.client.delete(f"/api/modelos-pacote/{modelo.id}/")
        self.assertEqual(r.status_code, status.HTTP_204_NO_CONTENT)

    def test_cliente_com_agenda_ou_pacote_nao_inativa(self):
        agendamento = self.agendar_futuro()
        r = self.client.delete(f"/api/clientes/{self.cliente.id}/")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        agendamento.status = Agendamento.CANCELADO
        agendamento.save()
        pacote = self.pacote()
        r = self.client.delete(f"/api/clientes/{self.cliente.id}/")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        pacote.status = Pacote.CANCELADO
        pacote.save()
        r = self.client.delete(f"/api/clientes/{self.cliente.id}/")
        self.assertEqual(r.status_code, status.HTTP_204_NO_CONTENT)


class ComandoPacotesAntigosTest(BaseFluxo):
    def preparar_pacote_sem_cobranca(self):
        from gestao.models import Cobranca, Pagamento

        pacote = self.pacote()
        Pagamento.objects.all().delete()
        Cobranca.objects.filter(origem_id=str(pacote.pk)).delete()
        return pacote

    def test_simulacao_nao_grava(self):
        from io import StringIO

        from django.core.management import call_command
        from gestao.models import Cobranca

        pacote = self.preparar_pacote_sem_cobranca()
        saida = StringIO()
        call_command("cobrancas_pacotes_antigos", stdout=saida)
        self.assertFalse(Cobranca.objects.filter(origem_id=str(pacote.pk)).exists())
        self.assertIn("Simulação", saida.getvalue())

    def test_aplicar_em_aberto_e_quitado(self):
        from io import StringIO

        from django.core.management import call_command
        from gestao.models import Cobranca

        pacote = self.preparar_pacote_sem_cobranca()
        call_command("cobrancas_pacotes_antigos", "--aplicar", stdout=StringIO())
        c = Cobranca.objects.get(origem_id=str(pacote.pk))
        self.assertEqual(c.status, Cobranca.ABERTA)
        c.delete()
        saida = StringIO()
        call_command(
            "cobrancas_pacotes_antigos",
            "--aplicar",
            "--marcar-pago-ate",
            "2099-01-01",
            stdout=saida,
        )
        c = Cobranca.objects.get(origem_id=str(pacote.pk))
        self.assertEqual(c.status, Cobranca.PAGA)


class PaginacaoOpcionalTest(BaseFluxo):
    def test_sem_parametros_lista_completa(self):
        r = self.client.get("/api/clientes/")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertIsInstance(r.data, list)
        self.assertEqual(len(r.data), 1)

    def test_com_parametros_pagina(self):
        r = self.client.get("/api/clientes/?tamanho=1&page=1")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(r.data["count"], 1)
        self.assertEqual(len(r.data["results"]), 1)
        r = self.client.get("/api/colaboradores/?page=1")
        self.assertIn("results", r.data)
        r = self.client.get("/api/servicos/?tamanho=500")
        self.assertIn("results", r.data)

    def test_busca_de_cliente(self):
        r = self.client.get("/api/clientes/?busca=cliente&page=1")
        self.assertEqual(r.data["count"], 1)
        r = self.client.get("/api/clientes/?busca=inexistente&page=1")
        self.assertEqual(r.data["count"], 0)
        r = self.client.get("/api/clientes/?busca=11144477735&page=1")
        self.assertEqual(r.data["count"], 1)
        r = self.client.get("/api/clientes/?status=INATIVO&page=1")
        self.assertEqual(r.data["count"], 0)
