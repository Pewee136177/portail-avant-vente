import uuid
from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from decimal import Decimal
from django.utils.crypto import salted_hmac


class Team(models.Model):
    name = models.CharField("Nom de l’équipe", max_length=80, unique=True)

    def __str__(self):
        return self.name


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Administrateur"
        SALES = "sales", "Commercial"
        ENGINEER = "engineer", "Avant-vente"
        MANAGER = "manager", "Manager AV"
        DIRECTOR = "director", "Direction"

    role = models.CharField("Profil", max_length=12, choices=Role.choices, default=Role.SALES)
    team = models.ForeignKey(
        Team, verbose_name="Équipe", null=True, blank=True, on_delete=models.PROTECT
    )
    read_cost = models.BooleanField("Consulter les coûts détaillés", default=False)
    read_margin = models.BooleanField("Consulter la marge", default=False)
    edit_catalog = models.BooleanField("Gérer le catalogue et les barèmes", default=False)
    session_epoch = models.PositiveIntegerField(default=1)

    def _get_session_auth_hash(self, secret=None):
        return salted_hmac(
            "atelier.session",
            f"{self.password}:{self.session_epoch}",
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    @property
    def is_portal_admin(self):
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def manages_catalog(self):
        return self.edit_catalog or self.is_superuser

    @property
    def label(self):
        return self.get_full_name() or self.username

    @property
    def profile_label(self):
        return "Administrateur" if self.is_portal_admin else self.get_role_display()


class Trade(models.Model):
    name = models.CharField("Métier", max_length=80, unique=True)

    def __str__(self):
        return self.name


class FeeRate(models.Model):
    class Method(models.TextChoices):
        REBUILD = "rebuild", "Reconstitution sur l’assiette"
        ADD = "add", "Majoration simple de l’assiette"

    trade = models.ForeignKey(Trade, verbose_name="Métier", on_delete=models.PROTECT)
    since = models.DateField("Applicable le", default=timezone.localdate)
    percent = models.DecimalField(
        "Taux métier en %",
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(Decimal("99.99"))],
    )
    method = models.CharField("Convention", max_length=10, choices=Method.choices)
    source = models.CharField("Source ou motif de publication", max_length=140)

    def __str__(self):
        return f"{self.trade} · {self.since} · {self.percent} %"


class Service(models.Model):
    code = models.SlugField("Référence", max_length=24, unique=True)
    name = models.CharField("Désignation", max_length=100)
    description = models.CharField("Description", max_length=240)
    search_terms = models.CharField("Mots-clés et synonymes", max_length=400, blank=True, default="", db_default="")
    customer_questions = models.TextField("Questions à poser au client", max_length=2000, blank=True, default="", db_default="")
    active = models.BooleanField("Proposer dans les nouveaux devis", default=True)

    def __str__(self):
        return f"{self.code} · {self.name}"


def price_field(label):
    return models.DecimalField(
        label, max_digits=10, decimal_places=2, validators=[MinValueValidator(0)]
    )


class Tariff(models.Model):
    service = models.ForeignKey(Service, verbose_name="Prestation", on_delete=models.PROTECT)
    since = models.DateField("Applicable le", default=timezone.localdate)
    source = models.CharField("Source ou motif de publication", max_length=140)
    tech_trade = models.ForeignKey(
        Trade,
        verbose_name="Métier de la réalisation technique",
        on_delete=models.PROTECT,
        related_name="+",
    )
    pilot_trade = models.ForeignKey(
        Trade, verbose_name="Métier du pilotage interne", on_delete=models.PROTECT, related_name="+"
    )
    tech = price_field("Pose interne par équipement (€)")
    partner = price_field("Pose sous-traitée par équipement (€)")
    pilot = price_field("Pilotage interne par heure (€)")
    partner_pilot = price_field("Pilotage sous-traité par heure (€)")
    supply = price_field("Fournitures par site (€)")
    travel = price_field("Déplacement par visite (€)")
    sell_unit = price_field("Prix HT par équipement (€)")
    sell_pilot = price_field("Prix HT par heure de pilotage (€)")
    sell_supply = price_field("Prix HT des fournitures par site (€)")
    sell_travel = price_field("Prix HT par déplacement (€)")


class Case(models.Model):
    class Outcome(models.TextChoices):
        OPEN = "open", "Ouverte"
        WON = "won", "Gagnée"
        LOST = "lost", "Perdue"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField("Objet de l’affaire", max_length=140)
    client = models.CharField("Client", max_length=100)
    owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="owned")
    team = models.ForeignKey(Team, on_delete=models.PROTECT)
    outcome = models.CharField(
        "Issue commerciale", max_length=10, choices=Outcome.choices, default=Outcome.OPEN
    )
    created = models.DateTimeField(auto_now_add=True)

    @property
    def ref(self):
        return f"AV-{str(self.pk)[:8].upper()}"


class Support(models.Model):
    class State(models.TextChoices):
        QUEUED = "queued", "À qualifier"
        ASSIGNED = "assigned", "Affectée"
        STUDY = "study", "En étude"
        WAIT = "wait", "En attente"
        DONE = "done", "Livrée"

    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="requests")
    brief = models.TextField("Besoin et livrable attendu", max_length=2500)
    due = models.DateField("Date souhaitée", null=True, blank=True)
    source_quote = models.ForeignKey(
        "Quote", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    handoff = models.JSONField(default=dict, blank=True)
    submission_id = models.UUIDField(null=True, editable=False)
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED)
    assignee = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="assignments"
    )
    note = models.CharField("Motif d’attente ou livrable", max_length=250, blank=True)
    remaining_minutes = models.PositiveIntegerField("Reste à faire AV (minutes)", null=True, blank=True)
    estimated_at = models.DateTimeField(null=True, editable=False)
    estimated_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, editable=False, related_name="+"
    )
    revision = models.PositiveIntegerField(default=1)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["case"], condition=~Q(state="done"), name="av_one_active_request"
            ),
            models.UniqueConstraint(fields=["case", "submission_id"], name="av_support_submission"),
        ]


class Activity(models.Model):
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="activities")
    person = models.ForeignKey(User, on_delete=models.PROTECT)
    day = models.DateField("Jour travaillé", default=timezone.localdate)
    minutes = models.PositiveIntegerField(
        "Temps réalisé en minutes", validators=[MinValueValidator(1), MaxValueValidator(1440)]
    )
    kind = models.CharField(
        "Activité",
        max_length=16,
        choices=[
            ("cadrage", "Cadrage"),
            ("etude", "Étude technique"),
            ("chiffrage", "Chiffrage"),
            ("redaction", "Rédaction"),
            ("soutenance", "Soutenance"),
        ],
    )
    note = models.CharField("Commentaire", max_length=200, blank=True)


class Quote(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="quotes")
    service = models.ForeignKey(Service, on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    revision = models.PositiveIntegerField(default=1)
    valuation = models.DateField(default=timezone.localdate)
    answers = models.JSONField()
    snapshot = models.JSONField()
    created = models.DateTimeField(auto_now_add=True)
    issued = models.DateTimeField(null=True, blank=True)
    issued_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True)
    pdf = models.BinaryField(null=True, editable=False)

    @property
    def incomplete(self):
        return self.snapshot.get("status") == "incomplete"

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["case", "number"], name="av_quote_version"),
            models.UniqueConstraint(
                fields=["case"], condition=Q(issued__isnull=True), name="av_one_draft"
            ),
        ]


class Event(models.Model):
    happened = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(User, on_delete=models.PROTECT, null=True)
    case = models.ForeignKey(Case, on_delete=models.PROTECT, null=True, related_name="events")
    internal_activity = models.BooleanField(default=False, db_default=False)
    label = models.CharField(max_length=220)

    def __str__(self):
        return self.label
