from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import Pacote
from gestao.models import Cobranca, ContaFinanceira, FormaPagamento
from gestao.erros import RegraGestaoError
from gestao.servicos_financeiro import (
    criar_cobranca,
    registrar_pagamento,
    somar_meses,
)


class Command(BaseCommand):
    help = "Cria as cobranças dos pacotes anteriores ao módulo financeiro."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true")
        parser.add_argument("--clinica", type=str, default="")
        parser.add_argument("--marcar-pago-ate", dest="corte", type=str, default="")

    def handle(self, *args, **opcoes):
        aplicar = opcoes["aplicar"]
        corte = None

        if opcoes["corte"]:
            try:
                corte = datetime.strptime(opcoes["corte"], "%Y-%m-%d").date()
            except ValueError:
                raise CommandError("Use a data no formato AAAA-MM-DD.")

        pacotes = Pacote.objects.exclude(status=Pacote.CANCELADO).select_related(
            "clinica", "cliente", "modelo"
        )

        if opcoes["clinica"]:
            pacotes = pacotes.filter(clinica_id=opcoes["clinica"])

        existentes = set(
            Cobranca.objects.filter(origem_tipo=Cobranca.PACOTE).values_list(
                "origem_id", flat=True
            )
        )

        total = criadas = pagas = falhas = 0
        hoje = timezone.localdate()

        for pacote in pacotes.order_by("id"):
            if str(pacote.pk) in existentes:
                continue

            try:
                valor = Decimal(str(pacote.valor_total or 0))
            except (InvalidOperation, ValueError):
                valor = Decimal("0")

            if valor <= 0:
                continue

            total += 1
            data_pacote = timezone.localtime(pacote.created_at).date()
            quitar = corte is not None and data_pacote <= corte

            if not aplicar:
                self.stdout.write(
                    f"Pacote {pacote.pk} ({data_pacote}) R$ {valor}: "
                    f"{'seria criada já paga' if quitar else 'seria criada em aberto'}"
                )
                continue

            try:
                with transaction.atomic():
                    vencimento = max(data_pacote, somar_meses(hoje, -12))
                    nome = pacote.modelo.nome if pacote.modelo_id else f"Pacote {pacote.pk}"
                    cobranca = criar_cobranca(
                        pacote.clinica,
                        None,
                        valor,
                        Cobranca.PACOTE,
                        f"Pacote: {nome}"[:150],
                        cliente=pacote.cliente,
                        origem_id=pacote.pk,
                        primeiro_vencimento=vencimento,
                    )
                    criadas += 1

                    if quitar:
                        forma = FormaPagamento.objects.filter(
                            clinica=pacote.clinica, tipo=FormaPagamento.OUTRO, ativa=True
                        ).first()

                        if forma is None:
                            forma, _ = FormaPagamento.objects.get_or_create(
                                clinica=pacote.clinica,
                                nome="Pagamento anterior ao sistema",
                                defaults={"tipo": FormaPagamento.OUTRO},
                            )
                        conta = ContaFinanceira.objects.filter(
                            clinica=pacote.clinica, ativa=True
                        ).first()

                        if forma is None or conta is None:
                            raise RegraGestaoError(
                                "A clínica não tem conta financeira ativa."
                            )

                        registrar_pagamento(
                            cobranca,
                            None,
                            forma,
                            conta,
                            valor,
                            data_pagamento=vencimento,
                            observacoes="Pacote anterior ao financeiro, quitado na migração.",
                        )
                        pagas += 1
            except Exception as erro:
                falhas += 1
                self.stdout.write(f"Pacote {pacote.pk} não migrado: {erro}")

        if aplicar:
            self.stdout.write(
                f"Pacotes sem cobrança: {total}. Cobranças criadas: {criadas}. "
                f"Quitadas: {pagas}. Falhas: {falhas}."
            )
        else:
            self.stdout.write(
                f"Simulação: {total} pacotes sem cobrança. Nada foi gravado. "
                "Rode de novo com --aplicar para gravar."
            )
