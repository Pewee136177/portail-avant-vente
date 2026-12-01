import sys
from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from atelier.models import Team, User
from atelier.services import log


class Command(BaseCommand):
    help = "Crée interactivement le premier administrateur uniquement si aucun administrateur actif n’existe."

    def handle(self, *args, **kwargs):
        if (
            User.objects.filter(is_active=True, role="admin").exists()
            or User.objects.filter(is_active=True, is_superuser=True).exists()
        ):
            self.stdout.write("Un administrateur actif existe déjà.")
            return
        if not sys.stdin.isatty():
            raise CommandError("Ouvrir une session interactive (ssh -t) et relancer l’installation pour créer le premier administrateur.")
        username = input("Identifiant du premier administrateur : ").strip()
        try:
            u = User(
                username=username,
                role=User.Role.ADMIN,
                is_superuser=True,
                is_staff=True,
                edit_catalog=True,
                team=Team.objects.order_by("pk").first(),
            )
            u.full_clean(exclude=["password"])
            password = getpass("Mot de passe : ")
            validate_password(password, u)
            if password != getpass("Confirmer le mot de passe : "):
                raise CommandError("Les mots de passe diffèrent.")
        except ValidationError as e:
            raise CommandError(" ".join(e.messages)) from e
        with transaction.atomic():
            Team.objects.select_for_update().get(name="Équipe pilote")
            if (
                User.objects.filter(is_active=True)
                .filter(Q(is_superuser=True) | Q(role="admin"))
                .exists()
            ):
                self.stdout.write("Un administrateur a déjà été créé.")
                return
            u.set_password(password)
            u.save()
            log(u, "Premier administrateur créé")
        self.stdout.write("Compte administrateur créé.")
