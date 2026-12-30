import io
import textwrap

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from xml.sax.saxutils import escape

PRIMARIA = "#1CA4A7"
SECUNDARIA = "#0B3042"
ESCURA = "#041F2E"
CLARA = "#C7E7E5"
FUNDO = "#E9ECEF"
POSITIVO = "#15803D"
NEGATIVO = "#B91C1C"
TEXTO = "#0F172A"
APOIO = "#64748B"


def _cor_tom(tom):
    return {"positivo": POSITIVO, "negativo": NEGATIVO}.get(tom, SECUNDARIA)


def _cabecalho_linhas(doc):
    linhas = [("Clínica", doc["clinica"])]
    if doc.get("cliente"):
        linhas.append((doc.get("rotulo_cliente", "Cliente"), doc["cliente"]))
    linhas.append(("Período", doc["periodo"]))
    linhas.append(("Gerado em", f"{doc['gerado_em']} por {doc['gerado_por']}"))
    return linhas


def para_texto(doc):
    largura = 78
    saida = [doc["titulo"].upper(), "=" * largura]

    for rotulo, valor in _cabecalho_linhas(doc):
        saida.append(f"{rotulo}: {valor}")

    saida.append("")
    saida.append("RESUMO")
    saida.append("-" * largura)

    for rotulo, valor, _ in doc["resumo"]:
        saida.append(f"{rotulo:<40}{valor:>{largura - 40}}")

    for secao in doc["secoes"]:
        saida.append("")
        saida.append(secao["titulo"].upper())
        saida.append("-" * largura)
        colunas = secao["colunas"]
        peso_total = sum(c[2] for c in colunas)
        larguras = [max(6, int((largura - len(colunas) + 1) * c[2] / peso_total)) for c in colunas]
        cab = []

        for (nome, alinh, _), w in zip(colunas, larguras):
            cab.append(f"{nome:>{w}}" if alinh == "r" else f"{nome:<{w}}")

        saida.append(" ".join(cab))

        for linha in secao["linhas"]:
            partes = []

            for celula, (_, alinh, _), w in zip(linha, colunas, larguras):
                texto = str(celula)

                if len(texto) > w:
                    texto = texto[: w - 1] + "…"

                partes.append(f"{texto:>{w}}" if alinh == "r" else f"{texto:<{w}}")

            saida.append(" ".join(partes))

        if secao["nota"]:
            saida.append(secao["nota"])

    saida.append("")
    saida.extend(textwrap.wrap(doc["rodape"], largura))
    return ("\n".join(saida) + "\n").encode("utf-8")


def para_pdf(doc):
    buffer = io.BytesIO()
    margem = 15 * mm
    pagina = A4
    util = pagina[0] - 2 * margem

    estilo_texto = ParagraphStyle("t", fontName="Helvetica", fontSize=8.5, leading=11, textColor=colors.HexColor(TEXTO))
    estilo_dir = ParagraphStyle("d", parent=estilo_texto, alignment=2)
    estilo_cab = ParagraphStyle("c", parent=estilo_texto, fontName="Helvetica-Bold", textColor=colors.white)
    estilo_cab_dir = ParagraphStyle("cd", parent=estilo_cab, alignment=2)
    estilo_secao = ParagraphStyle("s", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=colors.HexColor(SECUNDARIA), spaceBefore=10, spaceAfter=4)
    estilo_nota = ParagraphStyle("n", parent=estilo_texto, fontSize=7.5, textColor=colors.HexColor(APOIO))

    def desenhar_fundo(canvas, documento):
        canvas.saveState()
        largura, altura = pagina
        canvas.setFillColor(colors.HexColor(SECUNDARIA))
        canvas.rect(0, altura - 34 * mm, largura, 34 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.HexColor(PRIMARIA))
        canvas.rect(0, altura - 36 * mm, largura, 2 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 16)
        canvas.drawString(margem, altura - 16 * mm, doc["titulo"])
        canvas.setFont("Helvetica", 9)
        canvas.drawString(margem, altura - 23 * mm, doc["clinica"])
        extra = f"{doc['cliente']}  |  " if doc.get("cliente") else ""
        canvas.drawString(margem, altura - 28.5 * mm, f"{extra}Período: {doc['periodo']}")
        canvas.setFillColor(colors.HexColor(APOIO))
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(margem, 9 * mm, f"Gerado em {doc['gerado_em']} por {doc['gerado_por']}")
        canvas.drawRightString(largura - margem, 9 * mm, f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    conteudo = [Spacer(1, 26 * mm)]
    cartoes = []

    for rotulo, valor, tom in doc["resumo"]:
        cartoes.append(
            [
                Paragraph(f'<font size="7.5" color="{APOIO}">{escape(rotulo)}</font>', estilo_texto),
                Paragraph(f'<font size="12" color="{_cor_tom(tom)}"><b>{escape(valor)}</b></font>', estilo_texto),
            ]
        )

    por_linha = 4
    grade = []

    for i in range(0, len(cartoes), por_linha):
        fatia = cartoes[i : i + por_linha]
        fatia += [["", ""]] * (por_linha - len(fatia))
        grade.append([[c[0], c[1]] for c in fatia])

    tabela_cartoes = Table(grade, colWidths=[util / por_linha] * por_linha)
    tabela_cartoes.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(CLARA)),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.white),
                ("INNERGRID", (0, 0), (-1, -1), 2, colors.white),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    conteudo.append(tabela_cartoes)

    for secao in doc["secoes"]:
        colunas = secao["colunas"]
        peso = sum(c[2] for c in colunas)
        larguras = [util * c[2] / peso for c in colunas]
        dados = [
            [
                Paragraph(escape(nome), estilo_cab_dir if alinh == "r" else estilo_cab)
                for nome, alinh, _ in colunas
            ]
        ]

        for linha in secao["linhas"]:
            dados.append(
                [
                    Paragraph(escape(str(celula)), estilo_dir if alinh == "r" else estilo_texto)
                    for celula, (_, alinh, _) in zip(linha, colunas)
                ]
            )

        tabela = Table(dados, colWidths=larguras, repeatRows=1)
        tabela.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(PRIMARIA)),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F7F8")]),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor(FUNDO)),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        bloco = [Paragraph(escape(secao["titulo"]), estilo_secao)]
        conteudo.append(KeepTogether(bloco + [tabela]) if len(dados) <= 12 else bloco[0])

        if len(dados) > 12:
            conteudo.append(tabela)

        if secao["nota"]:
            conteudo.append(Paragraph(escape(secao["nota"]), estilo_nota))

    conteudo.append(Spacer(1, 8))
    conteudo.append(Paragraph(escape(doc["rodape"]), estilo_nota))

    modelo = SimpleDocTemplate(
        buffer,
        pagesize=pagina,
        leftMargin=margem,
        rightMargin=margem,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=doc["titulo"],
        author="OneClinic",
    )
    modelo.build(conteudo, onFirstPage=desenhar_fundo, onLaterPages=desenhar_fundo)
    return buffer.getvalue()


def para_png(doc):
    import pypdfium2 as pdfium
    from PIL import Image, ImageChops

    pdf = pdfium.PdfDocument(para_pdf(doc))
    paginas = []

    for indice in range(len(pdf)):
        imagem = pdf[indice].render(scale=2).to_pil().convert("RGB")

        if indice == len(pdf) - 1:
            fundo = Image.new("RGB", imagem.size, "white")
            caixa = ImageChops.difference(imagem.crop((0, 0, imagem.width, imagem.height - 120)), fundo.crop((0, 0, imagem.width, imagem.height - 120))).getbbox()

            if caixa:
                imagem = imagem.crop((0, 0, imagem.width, min(imagem.height, caixa[3] + 80)))

        paginas.append(imagem)

    largura = paginas[0].width
    altura = sum(p.height for p in paginas)
    final = Image.new("RGB", (largura, altura), "white")
    topo = 0

    for pagina in paginas:
        final.paste(pagina, (0, topo))
        topo += pagina.height

    saida = io.BytesIO()
    final.save(saida, format="PNG", optimize=True)
    pdf.close()
    return saida.getvalue()


FORMATOS = {
    "pdf": (para_pdf, "application/pdf"),
    "png": (para_png, "image/png"),
    "txt": (para_texto, "text/plain; charset=utf-8"),
}
