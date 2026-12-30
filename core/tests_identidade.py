from datetime import date

from django.core.cache import cache
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import Auditoria, Clinica, Cliente, Colaborador, Role, Usuario

SENHA = "Senha!Fortissima2026Azul"
CPF_ADMIN = "52998224725"
CPF_SECRETARIO = "11144477735"
CPF_CLIENTE = "39053344705"
CPF_NOVO = "16899535009"


def criar_clinica(cnpj):
    return Clinica.objects.create(
        cnpj=cnpj, razao_social="Clinica Teste", nome_fantasia="Teste",
        telefone="47991234567",
    )


class BaseIdentidade(APITestCase):
    def setUp(self):
        cache.clear()
        self.clinica = criar_clinica("11222333000181")
        self.outra = criar_clinica("11444777000161")
        self.admin_role, _ = Role.objects.get_or_create(nome=Role.ADMIN)
        self.sec_role, _ = Role.objects.get_or_create(nome=Role.SECRETARIO)
        self.prof_role, _ = Role.objects.get_or_create(nome=Role.PROFISSIONAL)
        self.admin = self.usuario(CPF_ADMIN, "Admin Teste")
        self.secretario = self.usuario(CPF_SECRETARIO, "Secretaria Teste")
        Colaborador.objects.create(usuario=self.admin, clinica=self.clinica, role=self.admin_role)
        Colaborador.objects.create(usuario=self.secretario, clinica=self.clinica, role=self.sec_role)

    def usuario(self, cpf, nome, senha=SENHA, nascimento=date(1990, 1, 1)):
        return Usuario.objects.create_user(
            cpf=cpf, nome_completo=nome, data_nascimento=nascimento, password=senha
        )

    def entrar(self, cpf, clinica=None):
        cache.clear()
        resposta = self.client.post(
            "/api/auth/login/", {"cpf": cpf, "password": SENHA}, format="json"
        )
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {resposta.data['access']}",
            HTTP_X_CLINICA_ID=str((clinica or self.clinica).id),
        )


class ClienteIdentidadeTestCase(BaseIdentidade):
    def setUp(self):
        super().setUp()
        self.pessoa = self.usuario(
            CPF_CLIENTE, "Nome Antigo", senha=None, nascimento=date(1900, 1, 1)
        )
        self.cliente = Cliente.objects.create(
            usuario=self.pessoa, clinica=self.clinica, telefone="47991234567"
        )

    def url(self):
        return f"/api/clientes/{self.cliente.id}/"

    def test_admin_corrige_nome_nascimento_e_cpf_de_quem_nao_tem_senha(self):
        self.entrar(CPF_ADMIN)
        resposta = self.client.patch(
            self.url(),
            {"nome_completo": "Maria Souza", "data_nascimento": "1992-05-10", "cpf": CPF_NOVO},
            format="json",
        )
        self.assertEqual(resposta.status_code, status.HTTP_200_OK, resposta.data)
        self.pessoa.refresh_from_db()
        self.assertEqual(self.pessoa.nome_completo, "Maria Souza")
        self.assertEqual(self.pessoa.data_nascimento, date(1992, 5, 10))
        self.assertEqual(self.pessoa.cpf, CPF_NOVO)

    def test_secretario_corrige_nome_mas_nao_cpf(self):
        self.entrar(CPF_SECRETARIO)
        ok = self.client.patch(self.url(), {"nome_completo": "Maria Souza"}, format="json")
        self.assertEqual(ok.status_code, status.HTTP_200_OK, ok.data)
        negado = self.client.patch(self.url(), {"cpf": CPF_NOVO}, format="json")
        self.assertEqual(negado.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cpf", negado.data)

    def test_pessoa_com_senha_nao_tem_identidade_alterada_pela_clinica(self):
        self.pessoa.set_password(SENHA)
        self.pessoa.save()
        self.entrar(CPF_ADMIN)
        resposta = self.client.patch(self.url(), {"nome_completo": "Maria Souza"}, format="json")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("nome_completo", resposta.data)
        self.pessoa.refresh_from_db()
        self.assertEqual(self.pessoa.nome_completo, "Nome Antigo")

    def test_pessoa_vinculada_a_outra_clinica_fica_protegida(self):
        Cliente.objects.create(usuario=self.pessoa, clinica=self.outra, telefone="47988887777")
        self.entrar(CPF_ADMIN)
        resposta = self.client.patch(self.url(), {"nome_completo": "Maria Souza"}, format="json")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cpf_de_outra_pessoa_e_recusado(self):
        self.entrar(CPF_ADMIN)
        resposta = self.client.patch(self.url(), {"cpf": CPF_SECRETARIO}, format="json")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)

    def test_reenvio_do_formulario_com_dados_legados_nao_quebra(self):
        self.entrar(CPF_ADMIN)
        resposta = self.client.patch(
            self.url(),
            {
                "nome_completo": "Nome Antigo",
                "cpf": "***.344.705-**",
                "data_nascimento": None,
                "telefone": "47991234568",
            },
            format="json",
        )
        self.assertEqual(resposta.status_code, status.HTTP_200_OK, resposta.data)
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.telefone, "47991234568")

    def test_flags_de_identidade_na_resposta(self):
        self.entrar(CPF_ADMIN)
        dados = self.client.get(self.url()).data
        self.assertTrue(dados["identidade_editavel"])
        self.assertTrue(dados["cpf_editavel"])
        self.entrar(CPF_SECRETARIO)
        dados = self.client.get(self.url()).data
        self.assertTrue(dados["identidade_editavel"])
        self.assertFalse(dados["cpf_editavel"])

    def test_vincular_cpf_existente_registra_auditoria(self):
        self.entrar(CPF_ADMIN)
        resposta = self.client.post(
            "/api/clientes/",
            {"cpf": CPF_ADMIN, "telefone": "47991234567"},
            format="json",
        )
        self.assertEqual(resposta.status_code, status.HTTP_201_CREATED, resposta.data)
        registro = Auditoria.objects.filter(entidade="Cliente", acao=Auditoria.CREATE).latest("id")
        self.assertTrue(registro.dados_novos["vinculou_usuario_existente"])


class ColaboradorTelefoneTestCase(BaseIdentidade):
    def setUp(self):
        super().setUp()
        self.prof = self.usuario("15350946056", "Profissional Teste")
        self.vinculo = Colaborador.objects.create(
            usuario=self.prof, clinica=self.clinica, role=self.prof_role
        )
        Colaborador.objects.create(usuario=self.prof, clinica=self.outra, role=self.prof_role)
        Cliente.objects.create(usuario=self.prof, clinica=self.clinica, telefone="47900000001".replace("900000001", "991111111"))

    def test_admin_define_telefone_do_colaborador(self):
        self.entrar(CPF_ADMIN)
        resposta = self.client.patch(
            f"/api/colaboradores/{self.vinculo.id}/", {"telefone": "47993334444"}, format="json"
        )
        self.assertEqual(resposta.status_code, status.HTTP_200_OK, resposta.data)
        self.vinculo.refresh_from_db()
        self.assertEqual(self.vinculo.telefone, "47993334444")

    def test_secretario_nao_altera_telefone_de_outro(self):
        self.entrar(CPF_SECRETARIO)
        resposta = self.client.patch(
            f"/api/colaboradores/{self.vinculo.id}/", {"telefone": "47993334444"}, format="json"
        )
        self.assertEqual(resposta.status_code, status.HTTP_403_FORBIDDEN)

    def test_proprio_colaborador_altera_so_o_vinculo_da_clinica_ativa(self):
        self.entrar("15350946056")
        resposta = self.client.patch(
            "/api/colaboradores/meu-vinculo/", {"telefone": "47995556666"}, format="json"
        )
        self.assertEqual(resposta.status_code, status.HTTP_200_OK, resposta.data)
        self.vinculo.refresh_from_db()
        self.assertEqual(self.vinculo.telefone, "47995556666")
        outro = Colaborador.objects.get(usuario=self.prof, clinica=self.outra)
        self.assertEqual(outro.telefone, "")
        self.assertEqual(
            Cliente.objects.get(usuario=self.prof, clinica=self.clinica).telefone,
            "47991111111",
        )

    def test_telefone_invalido_e_recusado(self):
        self.entrar("15350946056")
        resposta = self.client.patch(
            "/api/colaboradores/meu-vinculo/", {"telefone": "00999999999"}, format="json"
        )
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)

    def test_telefone_pode_ser_limpo(self):
        self.entrar("15350946056")
        self.client.patch("/api/colaboradores/meu-vinculo/", {"telefone": "47995556666"}, format="json")
        resposta = self.client.patch("/api/colaboradores/meu-vinculo/", {"telefone": ""}, format="json")
        self.assertEqual(resposta.status_code, status.HTTP_200_OK)
        self.assertEqual(resposta.data["telefone"], "")


class CnpjTrocaTestCase(BaseIdentidade):
    url = "/api/clinica/atual/"

    def dados(self, **extra):
        base = {
            "cnpj": "11.222.333/0001-81",
            "razao_social": "Clinica Teste",
            "nome_fantasia": "Teste",
            "telefone": "47991234567",
        }
        base.update(extra)
        return base

    def test_salvar_sem_mudar_cnpj_nao_pede_senha(self):
        self.entrar(CPF_ADMIN)
        resposta = self.client.patch(self.url, self.dados(nome_fantasia="Novo Nome"), format="json")
        self.assertEqual(resposta.status_code, status.HTTP_200_OK, resposta.data)

    def test_trocar_cnpj_exige_senha(self):
        self.entrar(CPF_ADMIN)
        resposta = self.client.patch(self.url, self.dados(cnpj="11444777000161".replace("61", "61")), format="json")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)

    def test_senha_incorreta_nao_troca(self):
        self.entrar(CPF_ADMIN)
        self.clinica.refresh_from_db()
        antigo = self.clinica.cnpj
        resposta = self.client.patch(
            self.url, self.dados(cnpj="45.723.174/0001-10", senha_atual="errada"), format="json"
        )
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("senha_atual", resposta.data)
        self.clinica.refresh_from_db()
        self.assertEqual(self.clinica.cnpj, antigo)

    def test_senha_correta_troca_e_audita(self):
        self.entrar(CPF_ADMIN)
        resposta = self.client.patch(
            self.url, self.dados(cnpj="45.723.174/0001-10", senha_atual=SENHA), format="json"
        )
        self.assertEqual(resposta.status_code, status.HTTP_200_OK, resposta.data)
        self.clinica.refresh_from_db()
        self.assertEqual(self.clinica.cnpj, "45723174000110")
        registro = Auditoria.objects.filter(entidade="Clinica", acao=Auditoria.UPDATE).latest("id")
        self.assertEqual(registro.dados_anteriores["cnpj"], "11222333000181")
        self.assertEqual(registro.dados_novos["cnpj"], "45723174000110")

    def test_tentativas_de_senha_sao_limitadas(self):
        self.entrar(CPF_ADMIN)
        codigos = [
            self.client.patch(
                self.url, self.dados(cnpj="45.723.174/0001-10", senha_atual="errada"), format="json"
            ).status_code
            for _ in range(7)
        ]
        self.assertIn(status.HTTP_429_TOO_MANY_REQUESTS, codigos)
