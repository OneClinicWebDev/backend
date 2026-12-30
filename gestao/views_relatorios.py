import csv
import io

from django.http import HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import Auditoria

from .auditoria import auditar
from .base_views import GestaoMixin
from .erros import RegraGestaoError
from .permissoes import ADMIN_SEC
from .relatorios import LIBERADOS_SECRETARIO, RELATORIOS, ROTULOS, gerar_relatorio
from .render_extrato import FORMATOS
from .views_extratos import LimiteExtratos

LIMITES = {"json": 400, "pdf": 1500, "txt": 1500, "png": 300, "csv": 5000}


class LimiteRelatorios(LimiteExtratos):
    scope = "relatorios"

    def get_rate(self):
        return "40/min"


def _seguro(celula):
    texto = str(celula)

    if texto and (texto[0] in "=+@\t\r" or (texto[0] == "-" and not texto.startswith("-R$"))):
        return "'" + texto

    return texto


def para_csv(doc):
    saida = io.StringIO()
    w = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    w.writerow([doc["titulo"]])
    w.writerow(["Clínica", _seguro(doc["clinica"])])
    w.writerow(["Período", doc["periodo"]])

    if doc.get("cliente"):
        w.writerow(["Filtros", _seguro(doc["cliente"])])

    w.writerow(["Gerado em", f"{doc['gerado_em']} por {_seguro(doc['gerado_por'])}"])
    w.writerow([])

    for rotulo, valor, _ in doc["resumo"]:
        w.writerow([rotulo, valor])

    for secao in doc["secoes"]:
        w.writerow([])
        w.writerow([secao["titulo"]])
        w.writerow([c[0] for c in secao["colunas"]])

        for linha in secao["linhas"]:
            w.writerow([_seguro(c) for c in linha])

        if secao["nota"]:
            w.writerow([secao["nota"]])

    return ("\ufeff" + saida.getvalue()).encode("utf-8")


def para_json(doc):
    return {
        "tipo": doc["tipo"],
        "titulo": doc["titulo"],
        "periodo": doc["periodo"],
        "filtros": doc.get("cliente", ""),
        "gerado_em": doc["gerado_em"],
        "resumo": [{"rotulo": r, "valor": v, "tom": t} for r, v, t in doc["resumo"]],
        "secoes": [
            {
                "titulo": s["titulo"],
                "colunas": [{"nome": c[0], "alinhamento": c[1]} for c in s["colunas"]],
                "linhas": [[str(c) for c in linha] for linha in s["linhas"]],
                "nota": s["nota"],
            }
            for s in doc["secoes"]
        ],
    }


FORMATOS_REL = {**FORMATOS, "csv": (para_csv, "text/csv; charset=utf-8")}


class RelatorioListaView(GestaoMixin, APIView):
    throttle_classes = [LimiteRelatorios]
    papeis = {"*": ADMIN_SEC}

    def get(self, request):
        liberados = [t for t in RELATORIOS if request.role == "ADMIN" or t in LIBERADOS_SECRETARIO]
        return Response([{"tipo": t, "rotulo": ROTULOS[t]} for t in liberados])


class RelatorioView(GestaoMixin, APIView):
    throttle_classes = [LimiteRelatorios]
    papeis = {"*": ADMIN_SEC}

    def get(self, request, tipo):
        if tipo not in RELATORIOS:
            raise RegraGestaoError("Relatório inexistente.")

        if request.role != "ADMIN" and tipo not in LIBERADOS_SECRETARIO:
            return Response(
                {"detail": "Este relatório está disponível apenas para administradores."},
                status=403,
            )

        formato = str(request.query_params.get("formato", "json")).lower()

        if formato != "json" and formato not in FORMATOS_REL:
            raise RegraGestaoError("Formato inválido. Use json, pdf, png, txt ou csv.")

        clinica = self.get_clinica()
        doc = gerar_relatorio(
            clinica,
            tipo,
            request.query_params,
            request.user.nome_completo,
            limite=LIMITES[formato],
        )

        if formato == "json":
            return Response(para_json(doc))

        auditar(
            clinica,
            request.user,
            Auditoria.CREATE,
            "Relatorio",
            clinica,
            None,
            {"tipo": tipo, "formato": formato, "periodo": doc["periodo"], "filtros": doc.get("cliente", "")},
            request,
        )
        renderizar, conteudo_tipo = FORMATOS_REL[formato]
        resposta = HttpResponse(renderizar(doc), content_type=conteudo_tipo)
        disposicao = "inline" if request.query_params.get("inline") == "1" and formato != "csv" else "attachment"
        resposta["Content-Disposition"] = f'{disposicao}; filename="relatorio-{tipo}.{formato}"'
        resposta["Cache-Control"] = "no-store"
        resposta["X-Content-Type-Options"] = "nosniff"
        resposta["Access-Control-Expose-Headers"] = "Content-Disposition"
        return resposta
