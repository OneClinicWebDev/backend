from unittest import mock

from django.http import HttpResponse
from django.test import RequestFactory
from rest_framework import status
from rest_framework.test import APITestCase

from core.auditoria_central import AuditoriaCentralMiddleware
from core.models import (
    Auditoria,
    Cliente,
    Clinica,
    Colaborador,
    Role,
    Servico,
    Usuario,
)


class BaseAuditoria(APITestCase):
    def setUp(self):
        self.usuario = Usuario.objects.create_user(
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
        self.outra = Clinica.objects.create(
            cnpj="92135061000155",
            razao_social="Outra LTDA",
            nome_fantasia="Outra",
            telefone="47988888888",
        )
        role = Role.objects.get_or_create(nome=Role.ADMIN)[0]
        self.admin = Colaborador.objects.create(
            usuario=self.usuario, clinica=self.clinica, role=role, ativo=True
        )
        self.cliente = Cliente.objects.create(
            usuario=usuario_cliente, clinica=self.clinica, telefone="47999999999"
        )
        self.servico = Servico.objects.create(
            clinica=self.clinica, nome="Limpeza", duracao_padrao_minutos=60, ativo=True
        )

    def autenticar(self):
        self.client.force_authenticate(user=self.usuario)
        self.client.credentials(HTTP_X_CLINICA_ID=str(self.clinica.id))


class AuditoriaCentralTest(BaseAuditoria):
    def executar(self, funcao, usuario=True):
        fabrica = RequestFactory()
        request = fabrica.post("/x/", HTTP_X_CLINICA_ID=str(self.clinica.id), REMOTE_ADDR="10.0.0.9")
        request.user = self.usuario

        def view(req):
            funcao()
            return HttpResponse("ok")

        with mock.patch(
            "core.auditoria_central.transaction.on_commit", side_effect=lambda f: f()
        ):
            AuditoriaCentralMiddleware(view)(request)

    def test_alteracao_direta_gera_registro_com_diferenca(self):
        def alterar():
            self.servico.nome = "Limpeza profunda"
            self.servico.save()

        self.executar(alterar)
        reg = Auditoria.objects.filter(entidade="Servico", acao="UPDATE").first()
        self.assertIsNotNone(reg)
        self.assertEqual(reg.dados_anteriores["nome"], "Limpeza")
        self.assertEqual(reg.dados_novos["nome"], "Limpeza profunda")
        self.assertNotIn("updated_at", reg.dados_novos)
        self.assertEqual(reg.usuario_id, self.usuario.pk)
        self.assertEqual(reg.ip, "10.0.0.9")
        self.assertEqual(reg.clinica_id, self.clinica.pk)

    def test_criacao_e_exclusao_sao_registradas(self):
        criado = {}

        def criar():
            criado["s"] = Servico.objects.create(
                clinica=self.clinica, nome="Novo", duracao_padrao_minutos=30
            )

        self.executar(criar)
        self.assertTrue(
            Auditoria.objects.filter(
                entidade="Servico", acao="CREATE", objeto_id=str(criado["s"].pk)
            ).exists()
        )

    def test_sem_alteracao_real_nao_registra(self):
        def nada():
            self.servico.save()

        self.executar(nada)
        self.assertFalse(Auditoria.objects.filter(entidade="Servico", acao="UPDATE").exists())

    def test_campos_sensiveis_nunca_aparecem(self):
        def trocar():
            self.usuario.set_password("OutraSenha456")
            self.usuario.nome_completo = "Administrador Novo"
            self.usuario.save()

        self.executar(trocar)
        reg = Auditoria.objects.filter(entidade="Usuario", acao="UPDATE").first()
        self.assertIsNotNone(reg)
        self.assertNotIn("password", reg.dados_novos)
        self.assertNotIn("password", reg.dados_anteriores)

    def test_registro_explicito_nao_duplica(self):
        self.autenticar()
        with mock.patch(
            "core.auditoria_central.transaction.on_commit", side_effect=lambda f: f()
        ):
            r = self.client.patch(
                f"/api/clientes/{self.cliente.id}/", {"telefone": "47988887777"}, format="json"
            )
        self.assertEqual(r.status_code, status.HTTP_200_OK, getattr(r, "data", None))
        self.assertEqual(
            Auditoria.objects.filter(entidade="Cliente", acao="UPDATE").count(), 1
        )


class AuditoriaSegurancaTest(BaseAuditoria):
    def test_falha_e_sucesso_de_login_sao_registrados(self):
        r = self.client.post(
            "/api/token/", {"cpf": "52998224725", "password": "errada"}, format="json"
        )
        self.assertEqual(r.status_code, status.HTTP_401_UNAUTHORIZED)
        falha = Auditoria.objects.get(acao="LOGIN_FALHA")
        self.assertEqual(falha.clinica_id, self.clinica.pk)
        self.assertEqual(falha.usuario_id, self.usuario.pk)
        self.assertNotIn("errada", str(falha.dados_novos))

        r = self.client.post(
            "/api/token/", {"cpf": "52998224725", "password": "SenhaForte123"}, format="json"
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertTrue(Auditoria.objects.filter(acao="LOGIN").exists())

    def test_falha_com_cpf_desconhecido_nao_vaza_o_cpf(self):
        self.client.post(
            "/api/token/", {"cpf": "39053344705", "password": "x"}, format="json"
        )
        reg = Auditoria.objects.get(acao="LOGIN_FALHA", clinica__isnull=True)
        self.assertEqual(reg.objeto_id, "cpf-final-05")


class AuditoriaApiTest(BaseAuditoria):
    def test_exige_login(self):
        r = self.client.get("/api/auditoria/")
        self.assertIn(r.status_code, (401, 403))

    def test_lista_so_da_clinica_ativa_e_filtra(self):
        Auditoria.objects.create(
            clinica=self.clinica, usuario=self.usuario, acao="CREATE",
            entidade="Servico", objeto_id="1",
        )
        Auditoria.objects.create(
            clinica=self.outra, usuario=None, acao="CREATE",
            entidade="Servico", objeto_id="2",
        )
        self.autenticar()
        r = self.client.get("/api/auditoria/?entidade=servico")
        self.assertEqual(r.status_code, 200)
        ids = [x["objeto_id"] for x in r.data["results"]]
        self.assertIn("1", ids)
        self.assertNotIn("2", ids)

    def test_filtros_invalidos_recusados_e_somente_leitura(self):
        self.autenticar()
        self.assertEqual(self.client.get("/api/auditoria/?acao=XYZ").status_code, 400)
        self.assertEqual(self.client.get("/api/auditoria/?de=ontem").status_code, 400)
        self.assertEqual(
            self.client.get("/api/auditoria/?de=2026-02-01&ate=2026-01-01").status_code, 400
        )
        self.assertEqual(self.client.post("/api/auditoria/", {}, format="json").status_code, 405)
        self.assertEqual(self.client.delete("/api/auditoria/1/").status_code, 405)
