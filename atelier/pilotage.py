from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Prefetch, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from .access import guard, manager, visible_cases
from .forms import DateInput
from .models import Activity, Case, Event, Support, User
from .views import blocked, case_for, lock_case, page, show


class EstimateForm(forms.Form):
    minutes = forms.IntegerField(
        label="Reste à faire (minutes)",
        required=False,
        min_value=0,
        max_value=2147483647,
        help_text="Pour 2 h 30, saisir 150. Laisser vide si la charge est inconnue. Saisir 0 si le travail prévu est terminé.",
    )
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)


class PeriodForm(forms.Form):
    du = forms.DateField(label="Activité du", widget=DateInput())
    au = forms.DateField(label="Au", widget=DateInput())

    def clean(self):
        data = super().clean()
        if data.get("du") and data.get("au") and data["du"] > data["au"]:
            self.add_error("au", "La fin de période doit suivre le début ou tomber le même jour.")
        return data


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def estimate(request, pk, sid):
    case = lock_case(request, pk) if request.method == "POST" else case_for(request, pk)
    row = get_object_or_404(Support, case=case, pk=sid)
    u = request.user
    if not manager(u) and not (u.role == User.Role.ENGINEER and row.assignee_id == u.pk):
        raise PermissionDenied
    if case.outcome != Case.Outcome.OPEN or row.state == Support.State.DONE:
        return blocked(request, case, "L’affaire ou la demande d’appui est clôturée.")
    form = EstimateForm(
        request.POST if request.method == "POST" else None,
        initial={"minutes": row.remaining_minutes, "revision": row.revision},
    )
    if request.method == "POST" and form.is_valid():
        if form.cleaned_data["revision"] != row.revision:
            return blocked(
                request, case, "La demande a changé. Relisez le reste à faire avant de le réviser."
            )
        row.remaining_minutes = form.cleaned_data["minutes"]
        row.revision += 1
        row.estimated_by = u
        row.estimated_at = timezone.now()
        row.save(update_fields=["remaining_minutes", "revision", "estimated_by", "estimated_at"])
        effort = "à estimer" if row.remaining_minutes is None else f"{row.remaining_minutes} min"
        Event.objects.create(
            actor=u,
            case=case,
            internal_activity=True,
            label=f"Reste à faire de l’appui n° {row.pk} · {effort}",
        )
        return redirect("affaire", pk=case.pk)
    return show(
        request,
        "form",
        nav="cases",
        case=case,
        sub=case.title,
        title=(
            "Estimer le reste à faire"
            if row.remaining_minutes is None
            else "Réviser le reste à faire"
        ),
        form=form,
        submit="Enregistrer l’estimation",
    )


def workload_by_person(activity, active):
    # Le déclarant conserve son réalisé après une réaffectation de la demande.
    done = dict(
        activity.values("person_id")
        .annotate(minutes=Sum("minutes"))
        .values_list("person_id", "minutes")
    )
    estimates = {
        row["assignee_id"]: row
        for row in active.values("assignee_id").annotate(
            active=Count("pk"),
            remaining=Sum("remaining_minutes"),
            missing=Count("pk", filter=Q(remaining_minutes__isnull=True)),
        )
    }
    ids = done.keys() | estimates.keys()
    users = User.objects.in_bulk(ids - {None})
    people = []
    for person_id in ids:
        estimate = estimates.get(person_id, {})
        people.append(
            {
                "id": person_id,
                "name": users[person_id].label if person_id else "À affecter",
                "done": done.get(person_id, 0),
                "active": estimate.get("active", 0),
                "remaining": estimate.get("remaining") or 0,
                "missing": estimate.get("missing", 0),
            }
        )
    return sorted(people, key=lambda row: (row["id"] is None, row["name"].casefold(), row["id"]))


@guard(lambda u: manager(u) and u.team_id is not None)
@require_GET
def dashboard(request):
    today = timezone.localdate()
    period = PeriodForm(
        {
            "du": request.GET.get("du", today.replace(day=1)),
            "au": request.GET.get("au", today),
        }
    )
    if not period.is_valid():
        return show(request, "pilotage", nav="pilotage", period=period)
    cases = visible_cases(request.user)
    work = Activity.objects.filter(
        case__in=cases, day__range=(period.cleaned_data["du"], period.cleaned_data["au"])
    )
    active = Support.objects.filter(case__in=cases, case__outcome=Case.Outcome.OPEN).exclude(
        state=Support.State.DONE
    )
    people = workload_by_person(work, active)
    case_minutes = (
        work.filter(case_id=OuterRef("pk"))
        .values("case_id")
        .annotate(minutes=Sum("minutes"))
        .values("minutes")
    )
    requests = active.select_related("assignee").only(
        "case_id",
        "assignee_id",
        "assignee__first_name",
        "assignee__last_name",
        "assignee__username",
        "due",
        "remaining_minutes",
        "estimated_at",
    )
    rows = (
        cases.annotate(done=Coalesce(Subquery(case_minutes), 0))
        .filter(Q(done__gt=0) | Exists(active.filter(case_id=OuterRef("pk"))))
        .prefetch_related(Prefetch("requests", queryset=requests, to_attr="current_support"))
        .order_by("client", "title", "pk")
    )
    return show(
        request,
        "pilotage",
        nav="pilotage",
        period=period,
        people=people,
        rows=page(request, rows),
        total_done=sum(row["done"] for row in people),
        total_remaining=sum(row["remaining"] for row in people),
        total_active=sum(row["active"] for row in people),
        missing=sum(row["missing"] for row in people),
        refreshed=timezone.now(),
    )
