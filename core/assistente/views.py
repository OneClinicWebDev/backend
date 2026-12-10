import logging
import os
import re
from google import genai
from google.genai import types
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import Clinica, Colaborador
from .catalog import obter_telas_permitidas
from .config import (
    LIMITE_CARACTERES_RESPOSTA,
    LIMITE_HISTORICO_MENSAGENS,
    MODELOS_DISPONIVEIS,
    PARAMETROS_GERACAO,
    montar_system_instruction,
)
from .tools import construir_tools_para_contexto

logger = logging.getLogger(__name__)

LIMITE_CARACTERES_MENSAGEM = 2000


def _erro_entrada(mensagem):
    return Response({"detail": mensagem}, status=status.HTTP_400_BAD_REQUEST)


def _rota_conhecida(rota, role):
    if not isinstance(rota, str):
        return ""

    base = rota.split("?")[0].split("#")[0].strip().rstrip("/")
    permitidas = {tela["rota"] for tela in obter_telas_permitidas(role)}

    return base if base in permitidas else ""


def _limitar_texto_resposta(
    texto: str, limite: int = LIMITE_CARACTERES_RESPOSTA
) -> str:
    limpo = (texto or "").strip()
    if len(limpo) <= limite:
        return limpo
    corte = limpo[:limite]
    ultimo_ponto = max(
        corte.rfind("."), corte.rfind("!"), corte.rfind("?"), corte.rfind("\n")
    )
    if ultimo_ponto > int(limite * 0.6):
        return corte[: ultimo_ponto + 1].strip()
    return corte.rstrip() + "..."


def _extrair_texto_seguro(response) -> str:
    try:
        texto = getattr(response, "text", None)
        if isinstance(texto, str) and texto.strip():
            return texto.strip()
    except Exception:
        logger.exception("Falha ao extrair texto da resposta do modelo.")

    try:
        candidatos = getattr(response, "candidates", None) or []
        partes = []
        for cand in candidatos:
            conteudo = getattr(cand, "content", None)
            for part in getattr(conteudo, "parts", None) or []:
                t = getattr(part, "text", None)
                if t:
                    partes.append(t)
        if partes:
            return "\n".join(partes).strip()
    except Exception:
        logger.exception("Falha ao percorrer candidates da resposta.")

    return ""


def _garantir_atalho_sugerido(
    texto: str, estado_acao: dict, role: str, rota_atual: str
) -> str:
    telas = obter_telas_permitidas(role)
    rota_atual_base = (rota_atual or "").split("?")[0].strip()

    if estado_acao["acao"] is None:
        texto_lower = texto.lower()
        for tela in telas:
            if tela["rota"] == rota_atual_base:
                continue
            titulo_lower = tela["titulo"].lower()
            if (
                tela["rota"] in texto
                or f"menu {titulo_lower}" in texto_lower
                or f"tela de {titulo_lower}" in texto_lower
                or f"aba {titulo_lower}" in texto_lower
            ):
                estado_acao["acao"] = {
                    "tipo": "NAVEGAR",
                    "rota": tela["rota"],
                    "titulo": tela["titulo"],
                    "auto": False,
                    "query": {},
                }
                break

    texto_limpo = re.sub(r"\s*\(`?/app/[a-z0-9\-/]+`?\)", "", texto)
    texto_limpo = re.sub(r"`?/app/[a-z0-9\-/]+`?", "", texto_limpo)
    return texto_limpo.strip()


class AssistenteChatView(APIView):
    permission_classes = [IsAuthenticated]

    def _obter_contexto(self, request):
        clinica = getattr(request, "clinica", None)

        if not clinica:
            clinica_id = (
                request.headers.get("X-Clinica-ID")
                or request.data.get("clinica_id")
                or ""
            )
            clinica_id = str(clinica_id).strip()
            if clinica_id:
                try:
                    clinica = Clinica.objects.filter(
                        id=clinica_id, ativo=True
                    ).first()
                except Exception:
                    clinica = None

        vinculos_qs = Colaborador.objects.select_related(
            "role", "clinica", "usuario"
        ).filter(usuario=request.user, ativo=True, clinica__ativo=True)

        if clinica:
            colaborador = vinculos_qs.filter(clinica=clinica).first()
            if not colaborador:
                raise PermissionDenied(
                    "Você não possui permissão ativa nesta clínica."
                )
        else:
            vinculos = list(vinculos_qs[:2])
            if len(vinculos) == 1:
                colaborador = vinculos[0]
                clinica = colaborador.clinica
            else:
                raise PermissionDenied(
                    "Selecione uma clínica ativa antes de usar o assistente."
                )

        return {
            "usuario": request.user,
            "clinica": clinica,
            "colaborador": colaborador,
            "role": colaborador.role.nome,
        }

    def post(self, request):
        if not isinstance(request.data, dict):
            return _erro_entrada("Digite uma mensagem para continuar.")

        try:
            contexto = self._obter_contexto(request)
        except PermissionDenied as exc:
            return Response(
                {"detail": str(exc.detail)},
                status=status.HTTP_403_FORBIDDEN,
            )
        except Exception:
            logger.exception("Erro ao resolver contexto do assistente.")
            return Response(
                {
                    "detail": "Não foi possível validar sua sessão no momento. Atualize a página e tente novamente."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        mensagem = request.data.get("mensagem")
        historico = request.data.get("historico") or []
        rota_atual = _rota_conhecida(
            request.data.get("rota_atual"), contexto["role"]
        )

        if not isinstance(mensagem, str) or not mensagem.strip():
            return _erro_entrada("Digite uma mensagem para continuar.")

        mensagem = mensagem.strip()

        if len(mensagem) > LIMITE_CARACTERES_MENSAGEM:
            return _erro_entrada(
                f"A mensagem pode ter no máximo {LIMITE_CARACTERES_MENSAGEM} "
                "caracteres. Resuma sua pergunta e envie novamente."
            )

        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            logger.error("GEMINI_API_KEY ausente nas variáveis de ambiente.")
            return Response(
                {
                    "detail": "O assistente está temporariamente indisponível. Tente novamente mais tarde."
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        tools, estado_acao = construir_tools_para_contexto(contexto)
        system_instruction = montar_system_instruction(contexto, rota_atual)

        contents = []
        if isinstance(historico, list):
            for item in historico[-LIMITE_HISTORICO_MENSAGENS:]:
                if not isinstance(item, dict):
                    continue
                papel = "model" if item.get("autor") == "ia" else "user"
                texto = item.get("texto")
                if not isinstance(texto, str):
                    continue
                texto = texto.strip()[:LIMITE_CARACTERES_MENSAGEM]
                if texto:
                    contents.append(
                        types.Content(
                            role=papel,
                            parts=[types.Part.from_text(text=texto)],
                        )
                    )

        contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=mensagem)],
            )
        )

        client = genai.Client(api_key=api_key)
        response = None
        ultimo_erro_tipo = "indisponivel"

        for modelo in MODELOS_DISPONIVEIS:
            try:
                response = client.models.generate_content(
                    model=modelo,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        tools=tools,
                        **PARAMETROS_GERACAO,
                    ),
                )
                break
            except Exception as exc:
                msg_erro = str(exc).lower()
                logger.error(
                    "Erro Gemini [%s] (%s): %s",
                    modelo,
                    type(exc).__name__,
                    exc,
                )

                if (
                    "api_key_invalid" in msg_erro
                    or "api key not valid" in msg_erro
                    or "permission_denied" in msg_erro
                    or "403" in msg_erro
                ):
                    ultimo_erro_tipo = "credencial"
                    break

                if "429" in msg_erro or "resource_exhausted" in msg_erro:
                    ultimo_erro_tipo = "cota"
                    continue

                ultimo_erro_tipo = "indisponivel"
                continue

        if response is None:
            if ultimo_erro_tipo == "cota":
                return Response(
                    {
                        "detail": "O limite de consultas do assistente foi atingido agora. Aguarde alguns segundos e tente novamente."
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            return Response(
                {
                    "detail": "Não foi possível processar sua solicitação agora. Tente novamente em instantes."
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        texto_bruto = _extrair_texto_seguro(response)

        if not texto_bruto and estado_acao["acao"]:
            texto_bruto = (
                f"Estou te direcionando para a tela de {estado_acao['acao']['titulo']}."
            )
        elif not texto_bruto:
            texto_bruto = (
                "Não encontrei informações suficientes para responder. Tente reformular sua pergunta."
            )

        texto_bruto = _garantir_atalho_sugerido(
            texto_bruto, estado_acao, contexto["role"], rota_atual
        )

        return Response(
            {
                "resposta": _limitar_texto_resposta(texto_bruto),
                "acao": estado_acao["acao"],
            },
            status=status.HTTP_200_OK,
        )