from datetime import date, timedelta

from django.core.cache import cache
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import Clinica, Colaborador, Role, Usuario

SENHA_FORTE = "Senha!Fortissima2026Azul"
CPF_ADMIN = "52998224725"
CPF_NOVO = "11144477735"


def anos_atras(anos):
    hoje = date.today()
    return (hoje.replace(year=hoje.year - anos) - timedelta(days=2)).isoformat()


class CadastroValidacoesTestCase(APITestCase):
    url = "/api/auth/criar-clinica/"

    def setUp(self):
        cache.clear()
        Role.objects.get_or_create(nome=Role.ADMIN)

    def payload(self, **extra):
        dados = {
            "cpf": CPF_ADMIN,
            "nome_completo": "Administrador Teste",
            "data_nascimento": "1990-01-15",
            "password": SENHA_FORTE,
            "confirmar_senha": SENHA_FORTE,
            "cnpj": "11222333000181",
            "razao_social": "Clinica Teste LTDA",
            "nome_fantasia": "Clinica Teste",
            "telefone": "47991234567",
        }
        dados.update(extra)
        return dados

    def enviar(self, **extra):
        cache.clear()
        return self.client.post(self.url, self.payload(**extra), format="json")

    def test_nome_com_numero_e_recusado(self):
        resposta = self.enviar(nome_completo="Admin 123")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("nome_completo", resposta.data)

    def test_nome_sem_sobrenome_e_recusado(self):
        resposta = self.enviar(nome_completo="Administrador")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)

    def test_senha_fraca_em_conta_nova_e_recusada(self):
        resposta = self.enviar(password="abcdefgh", confirmar_senha="abcdefgh")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password", resposta.data)
        self.assertEqual(Clinica.objects.count(), 0)

    def test_confirmacao_diferente_e_recusada(self):
        resposta = self.enviar(confirmar_senha="Outra!Senha2026Azul")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("confirmar_senha", resposta.data)

    def test_menor_de_18_nao_cria_clinica(self):
        resposta = self.enviar(data_nascimento=anos_atras(17))
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("data_nascimento", resposta.data)

    def test_telefone_com_ddd_inexistente_e_recusado(self):
        resposta = self.enviar(telefone="00991234567")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("telefone", resposta.data)

    def test_fantasia_sem_letras_e_recusada(self):
        resposta = self.enviar(nome_fantasia="12345")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("nome_fantasia", resposta.data)

    def test_cnpj_alfanumerico_e_aceito(self):
        resposta = self.enviar(cnpj="12.ABC.345/01DE-35")
        self.assertEqual(resposta.status_code, status.HTTP_201_CREATED, resposta.data)
        self.assertEqual(Clinica.objects.get().cnpj, "12ABC34501DE35")

    def test_cnpj_alfanumerico_com_digito_errado_e_recusado(self):
        resposta = self.enviar(cnpj="12ABC34501DE36")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cnpj", resposta.data)


class LoginSenhaFracaTestCase(APITestCase):
    def setUp(self):
        cache.clear()

    def entrar(self, cpf, senha):
        cache.clear()
        return self.client.post(
            "/api/auth/login/", {"cpf": cpf, "password": senha}, format="json"
        )

    def test_senha_antiga_fraca_entra_com_alerta(self):
        Usuario.objects.create_user(
            cpf=CPF_ADMIN, nome_completo="Usuario Antigo",
            data_nascimento=date(1990, 1, 1), password="senha123",
        )
        resposta = self.entrar(CPF_ADMIN, "senha123")
        self.assertEqual(resposta.status_code, status.HTTP_200_OK)
        self.assertTrue(resposta.data["senha_fraca"])

    def test_senha_forte_nao_gera_alerta(self):
        Usuario.objects.create_user(
            cpf=CPF_ADMIN, nome_completo="Usuario Novo",
            data_nascimento=date(1990, 1, 1), password=SENHA_FORTE,
        )
        resposta = self.entrar(CPF_ADMIN, SENHA_FORTE)
        self.assertFalse(resposta.data["senha_fraca"])

    def test_senha_acima_de_128_e_recusada(self):
        resposta = self.entrar(CPF_ADMIN, "a" * 129)
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)


class ColaboradorValidacoesTestCase(APITestCase):
    def setUp(self):
        cache.clear()
        self.clinica = Clinica.objects.create(
            cnpj="11222333000181", razao_social="Clinica Teste",
            nome_fantasia="Teste", telefone="47991234567",
        )
        self.role_admin, _ = Role.objects.get_or_create(nome=Role.ADMIN)
        self.role_prof, _ = Role.objects.get_or_create(nome=Role.PROFISSIONAL)
        admin = Usuario.objects.create_user(
            cpf=CPF_ADMIN, nome_completo="Admin Teste",
            data_nascimento=date(1990, 1, 1), password=SENHA_FORTE,
        )
        Colaborador.objects.create(
            usuario=admin, clinica=self.clinica, role=self.role_admin
        )
        resposta = self.client.post(
            "/api/auth/login/",
            {"cpf": CPF_ADMIN, "password": SENHA_FORTE},
            format="json",
        )
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {resposta.data['access']}",
            HTTP_X_CLINICA_ID=str(self.clinica.id),
        )

    def criar(self, **extra):
        dados = {
            "cpf": CPF_NOVO,
            "nome_completo": "Maria da Silva",
            "data_nascimento": "1995-03-10",
            "role": self.role_prof.id,
        }
        dados.update(extra)
        return self.client.post("/api/colaboradores/", dados, format="json")

    def test_cria_colaborador_valido(self):
        resposta = self.criar()
        self.assertEqual(resposta.status_code, status.HTTP_201_CREATED, resposta.data)
        usuario = Usuario.objects.get(cpf=CPF_NOVO)
        self.assertEqual(usuario.data_nascimento, date(1995, 3, 10))

    def test_sem_nascimento_e_recusado(self):
        resposta = self.criar(data_nascimento=None)
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("data_nascimento", resposta.data)
        self.assertFalse(Usuario.objects.filter(cpf=CPF_NOVO).exists())

    def test_menor_de_16_e_recusado(self):
        resposta = self.criar(data_nascimento=anos_atras(15))
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)

    def test_de_16_anos_e_aceito(self):
        resposta = self.criar(data_nascimento=anos_atras(17))
        self.assertEqual(resposta.status_code, status.HTTP_201_CREATED, resposta.data)

    def test_admin_exige_18_anos(self):
        resposta = self.criar(
            data_nascimento=anos_atras(17), role=self.role_admin.id
        )
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)

    def test_sem_nome_e_recusado(self):
        resposta = self.criar(nome_completo="")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Usuario.objects.filter(cpf=CPF_NOVO).exists())

    def test_nome_com_simbolos_e_recusado(self):
        resposta = self.criar(nome_completo="@@@ 123")
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)