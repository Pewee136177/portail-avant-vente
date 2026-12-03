from datetime import date
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db import transaction
from atelier.models import Team, Trade, Service, Tariff, FeeRate


class Command(BaseCommand):
    help = "Crée l’équipe initiale et, sur demande, le catalogue fictif du prototype."

    def add_arguments(self, parser):
        parser.add_argument(
            "--demo",
            action="store_true",
            help="Charger la prestation de démonstration et ses tarifs fictifs.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        Team.objects.get_or_create(name="Équipe pilote")
        if options["demo"]:
            t, _ = Trade.objects.get_or_create(name="Déploiement")
            s, _ = Service.objects.get_or_create(
                code="DEP-POSTE",
                defaults={
                    "name": "Déploiement de postes sur site",
                    "search_terms": "renouvellement, installation, PC, parc informatique",
                    "customer_questions": (
                        "Combien de postes sont concernés sur chaque site ?\n"
                        "Qui assure le pilotage et la recette ?\n"
                        "Quelles contraintes d’accès ou d’horaires faut-il prévoir ?"
                    ),
                    "description": "Pose et recette de postes de travail, avec pilotage, fournitures et déplacements selon le besoin.",
                },
            )
            source = "Démonstration · hypothèses fictives"
            if not FeeRate.objects.filter(trade=t).exists():
                FeeRate.objects.create(
                    trade=t,
                    since=date(2020, 1, 1),
                    percent=Decimal("10"),
                    method="rebuild",
                    source=source,
                )
            if not Tariff.objects.filter(service=s).exists():
                Tariff.objects.create(
                    service=s,
                    since=date(2020, 1, 1),
                    source=source,
                    tech_trade=t,
                    pilot_trade=t,
                    tech=45,
                    partner=60,
                    pilot=45,
                    partner_pilot=60,
                    supply=30,
                    travel=20,
                    sell_unit=70,
                    sell_pilot=50,
                    sell_supply=30,
                    sell_travel=25,
                )
        self.stdout.write(
            "Équipe prête." + (" Catalogue de démonstration prêt." if options["demo"] else "")
        )
