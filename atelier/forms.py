from decimal import Decimal

from django import forms
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.utils import formats, timezone
from .pricing import ANSWER_FIELDS
from .models import User, Team, Trade, Service, Tariff, FeeRate, Case, Support, Activity


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class CaseForm(forms.ModelForm):
    operation = forms.UUIDField(widget=forms.HiddenInput)

    class Meta:
        model = Case
        fields = ["client", "title"]


class BriefForm(forms.ModelForm):
    operation = forms.UUIDField(required=False, widget=forms.HiddenInput)
    quote_revision = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)

    class Meta:
        model = Support
        fields = ["brief", "due"]
        widgets = {"due": DateInput(), "brief": forms.Textarea(attrs={"rows": 3})}


class ActivityForm(forms.ModelForm):
    operation = forms.UUIDField(widget=forms.HiddenInput)

    class Meta:
        model = Activity
        fields = ["day", "kind", "minutes", "note"]
        widgets = {"day": DateInput()}

    def clean_day(self):
        day = self.cleaned_data["day"]
        if day > timezone.localdate():
            raise ValidationError(
                "Le travail réalisé doit être daté d’aujourd’hui ou d’une date antérieure."
            )
        return day


class QuoteForm(forms.Form):
    service = forms.ModelChoiceField(
        label="Prestation du catalogue", queryset=Service.objects.none()
    )
    valuation = forms.DateField(
        label="Date du barème", widget=DateInput, initial=timezone.localdate
    )
    units = forms.IntegerField(
        label="Équipements à déployer", min_value=1, max_value=100000, initial=1
    )
    outsourced = forms.IntegerField(
        label="Dont équipements sous-traités", min_value=0, max_value=100000, initial=0
    )
    sites = forms.IntegerField(label="Nombre de sites", min_value=1, max_value=100000, initial=1)
    visits = forms.IntegerField(
        label="Visites physiques prévues", min_value=1, max_value=100000, initial=1
    )
    pilot = forms.ChoiceField(
        label="Qui assure le pilotage ?",
        choices=[
            ("none", "Le client"),
            ("internal", "Notre équipe interne"),
            ("partner", "Un sous-traitant"),
        ],
    )
    hours = forms.DecimalField(
        label="Heures de pilotage à vendre",
        min_value=0,
        max_value=100000,
        max_digits=9,
        decimal_places=2,
        initial=0,
    )
    supplies = forms.ChoiceField(
        label="Qui fournit les consommables ?",
        choices=[("client", "Le client"), ("provider", "Notre entreprise")],
    )
    travel = forms.ChoiceField(
        label="Déplacements",
        choices=[("included", "Compris dans le forfait"), ("extra", "Facturés par visite")],
    )
    schedule = forms.ChoiceField(
        label="Horaires et accès",
        choices=[
            ("standard", "Horaires et accès standard"),
            ("special", "Hors standard, étude nécessaire"),
        ],
    )
    acceptance = forms.ChoiceField(
        label="Qui assure la recette ?",
        choices=[
            ("us", "Notre équipe, incluse dans la pose"),
            ("client", "Le client"),
            ("unknown", "À confirmer"),
        ],
    )
    draft_id = forms.UUIDField(widget=forms.HiddenInput, required=False)
    revision = forms.IntegerField(widget=forms.HiddenInput, min_value=0, initial=0)

    def __init__(self, *args, partial=False, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = Service.objects.filter(active=True).order_by("name")
        for name in ANSWER_FIELDS:
            field = self.fields[name]
            field.widget.attrs["data-may-defer"] = "true"
            if isinstance(field, forms.ChoiceField):
                field.choices = [*field.choices, ("", "À confirmer")]
            if partial:
                field.required = False
                field.widget.attrs["required"] = True

    @classmethod
    def answer_rows(cls, answers):
        rows = []
        for name in ANSWER_FIELDS:
            field = cls.base_fields[name]
            value = answers.get(name)
            if value not in (None, ""):
                if isinstance(field, forms.ChoiceField):
                    value = dict(field.choices).get(value, value)
                elif isinstance(field, forms.DecimalField):
                    value = formats.localize(Decimal(value))
                else:
                    value = str(value)
            rows.append({"label": field.label, "value": value})
        return rows

    def steps(self):
        sections = [
            (
                "Besoin",
                "Prestation et périmètre",
                "Choisissez la prestation du catalogue et précisez le volume à déployer.",
                ("service", "valuation", "units", "sites"),
            ),
            (
                "Intervention",
                "Organisation de l’intervention",
                "Répartissez la réalisation et le pilotage entre vos équipes et vos partenaires.",
                ("outsourced", "visits", "pilot", "hours"),
            ),
            (
                "Conditions",
                "Conditions de réalisation",
                "Vérifiez les fournitures, les déplacements, les accès et la recette.",
                ("supplies", "travel", "schedule", "acceptance"),
            ),
            ("Synthèse", "Vérifier le chiffrage", "", ()),
        ]
        return [
            {
                "label": label,
                "title": title,
                "description": description,
                "fields": [self[name] for name in names],
            }
            for label, title, description, names in sections
        ]

    def clean(self):
        d = super().clean()
        units, outsourced = d.get("units"), d.get("outsourced")
        sites, visits = d.get("sites"), d.get("visits")
        hours, pilot = d.get("hours"), d.get("pilot")
        if units is not None and outsourced is not None and outsourced > units:
            self.add_error("outsourced", "La part sous-traitée dépasse le nombre d’équipements.")
        if sites is not None and visits is not None and visits < sites:
            self.add_error("visits", "Prévoir au moins une visite pour chaque site.")
        if units is not None and sites is not None and sites > units:
            self.add_error(
                "sites",
                "Une intervention de déploiement doit compter au moins un équipement par site.",
            )
        if hours is not None and (
            (pilot == "none" and hours != 0) or (pilot in ("internal", "partner") and hours == 0)
        ):
            self.add_error(
                "hours",
                "Indiquer zéro pour un pilotage client et une durée positive pour un pilotage vendu.",
            )
        return d


class UserForm(forms.ModelForm):
    password = forms.CharField(
        label="Mot de passe initial",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="En modification, laisser vide pour conserver le mot de passe.",
    )

    class Meta:
        model = User
        fields = [
            "username",
            "first_name",
            "last_name",
            "role",
            "team",
            "is_active",
            "read_cost",
            "read_margin",
            "edit_catalog",
        ]
        labels = {
            "username": "Identifiant",
            "first_name": "Prénom",
            "last_name": "Nom",
            "is_active": "Compte actif",
        }
        help_texts = {"username": "", "is_active": ""}

    def clean(self):
        d = super().clean()
        if not self.instance.pk and not d.get("password"):
            self.add_error("password", "Choisir un mot de passe pour le nouveau compte.")
        if (
            d.get("role") != User.Role.ADMIN
            and not self.instance.is_superuser
            and not d.get("team")
        ):
            self.add_error("team", "Une équipe est nécessaire pour ce profil.")
        if d.get("password"):
            candidate = User(
                username=d.get("username", ""),
                first_name=d.get("first_name", ""),
                last_name=d.get("last_name", ""),
            )
            try:
                password_validation.validate_password(d["password"], candidate)
            except ValidationError as e:
                self.add_error("password", e)
        return d

    def save(self, commit=True):
        u = super().save(commit=False)
        if self.cleaned_data.get("password"):
            u.set_password(self.cleaned_data["password"])
        if commit:
            u.save()
        return u


class TeamForm(forms.ModelForm):
    class Meta:
        model = Team
        fields = ["name"]


class TradeForm(forms.ModelForm):
    class Meta:
        model = Trade
        fields = ["name"]


class ServiceForm(forms.ModelForm):
    class Meta:
        model = Service
        fields = ["code", "name", "description", "search_terms", "customer_questions", "active"]
        widgets = {"customer_questions": forms.Textarea(attrs={"rows": 4})}
        help_texts = {
            "search_terms": "Ajoutez les termes que les commerciaux emploient pour chercher cette prestation.",
            "customer_questions": "Une question par ligne. Ces questions apparaissent dans le catalogue et servent à préparer l’entretien.",
        }


class TariffForm(forms.ModelForm):
    class Meta:
        model = Tariff
        exclude = []
        widgets = {"since": DateInput()}


class RateForm(forms.ModelForm):
    class Meta:
        model = FeeRate
        exclude = []
        widgets = {"since": DateInput()}
