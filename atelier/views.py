import uuid
from datetime import timedelta
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction, connection
from django.db.models import Count, Exists, OuterRef, Prefetch, Q, Subquery, Sum
from django.db.utils import DatabaseError
from django.http import HttpResponse, JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_GET, require_http_methods
from .access import visible_cases, sales, manager, assigned, can_edit, can_issue, guard
from .models import Case, Support, Activity, Quote, Service, User, Tariff
from .forms import CaseForm, BriefForm, ActivityForm, QuoteForm
from .services import draft_snapshot, inputs, log, price
from .documents import render_offer


def show(request, template, **context):
    return render(request, "atelier/" + template + ".html", context)


def case_for(request, pk):
    return get_object_or_404(visible_cases(request.user).select_related("owner", "team"), pk=pk)


def lock_case(request, pk):
    get_object_or_404(Case.objects.select_for_update(), pk=pk)
    return case_for(request, pk)


def page(request, rows):
    return Paginator(rows, 25).get_page(request.GET.get("page"))


def blocked(request, case, why):
    return render(request, "atelier/conflit.html", {"case": case, "why": why}, status=409)


@require_GET
def health(request):
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM atelier_team LIMIT 1")
    except DatabaseError:
        return JsonResponse({"service": "indisponible"}, status=503)
    return JsonResponse({"service": "disponible"})


def portfolio_rows(cases):
    active = Support.objects.exclude(state=Support.State.DONE).select_related("assignee").defer("handoff")
    last_offer = Quote.objects.filter(case_id=OuterRef("pk")).order_by("-number")
    return cases.select_related("owner").prefetch_related(
        Prefetch("requests", queryset=active, to_attr="active_support")
    ).annotate(
        last_price=Subquery(last_offer.values("snapshot__price")[:1]),
        last_version=Subquery(last_offer.values("number")[:1]),
        last_issued=Subquery(last_offer.values("issued")[:1]),
    )


def case_action(request):
    action = request.GET.get("action")
    return action if sales(request.user) and action in ("appui", "chiffrer") else ""


@login_required
def home(request):
    u = request.user
    if u.is_portal_admin:
        return redirect("administration")
    cases = visible_cases(u)
    studies = Support.objects.filter(case__in=cases).exclude(state=Support.State.DONE)
    # Une seule remise par affaire pour le volume proposé courant.
    latest = (
        Quote.objects.filter(case_id=OuterRef("case_id"), issued__isnull=False)
        .order_by("-number")
        .values("pk")[:1]
    )
    closed_quotes = Quote.objects.filter(case__in=cases, pk=Subquery(latest))
    volume = sum(
        (Decimal(v) for v in closed_quotes.values_list("snapshot__price", flat=True)), Decimal(0)
    )
    activities = Activity.objects.filter(case__in=cases)
    today = timezone.localdate()
    active = Support.objects.filter(case_id=OuterRef("pk")).exclude(state=Support.State.DONE)
    portfolio = cases.filter(outcome=Case.Outcome.OPEN).annotate(
        unassigned=Exists(active.filter(assignee__isnull=True)),
        upcoming=Exists(active.filter(due__range=(today, today + timedelta(days=10)))),
        waiting=Exists(active.filter(state=Support.State.WAIT)),
    )
    counts = portfolio.aggregate(
        all=Count("pk", distinct=True),
        upcoming_count=Count("pk", filter=Q(upcoming=True), distinct=True),
        unassigned_count=Count("pk", filter=Q(unassigned=True), distinct=True),
        waiting_count=Count("pk", filter=Q(waiting=True), distinct=True),
    )
    filters = [
        ("all", "Toutes", counts["all"]),
        ("upcoming", "À rendre sous 10 jours", counts["upcoming_count"]),
        ("unassigned", "À affecter", counts["unassigned_count"]),
        ("waiting", "En attente", counts["waiting_count"]),
    ]
    selected = request.GET.get("filtre", "all")
    if selected in ("upcoming", "unassigned", "waiting"):
        portfolio = portfolio.filter(**{selected: True})
    else:
        selected = "all"
    return show(
        request,
        "home",
        nav="home",
        open_count=counts["all"],
        studies_count=studies.count(),
        hours=Decimal(activities.aggregate(s=Sum("minutes"))["s"] or 0) / 60,
        volume=volume,
        rows=page(request, portfolio_rows(portfolio).order_by("-unassigned", "-created", "pk")),
        filters=filters,
        selected=selected,
        today=today,
        is_manager=manager(u),
        may_create=sales(u),
    )


def catalog_selection(request):
    value = request.GET.get("prestation")
    if value is None:
        return None
    if not value.isascii() or not value.isdigit() or len(value) > 19:
        raise Http404("Prestation introuvable.")
    return get_object_or_404(Service, pk=int(value), active=True)


@login_required
def cases_view(request):
    rows = visible_cases(request.user)
    action = case_action(request)
    selection = catalog_selection(request) if action == "chiffrer" else None
    if action:
        rows = rows.filter(outcome=Case.Outcome.OPEN, owner=request.user)
        if action == "appui":
            active = Support.objects.filter(case_id=OuterRef("pk")).exclude(state=Support.State.DONE)
            rows = rows.filter(~Exists(active))
    search = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("etat", "")
    if search:
        rows = rows.filter(Q(client__icontains=search) | Q(title__icontains=search))
    if not action and status in Case.Outcome.values:
        rows = rows.filter(outcome=status)
    return show(
        request,
        "cases",
        nav="cases",
        rows=page(request, portfolio_rows(rows).order_by("-created", "pk")),
        action=action,
        selection=selection,
        q=search,
        status=status,
        states=Case.Outcome.choices,
        may_create=sales(request.user),
    )


@guard(sales)
@require_http_methods(["GET", "POST"])
def new_case(request):
    action = case_action(request)
    selection = catalog_selection(request) if action == "chiffrer" else None
    form = CaseForm(request.POST or None, initial={"operation": uuid.uuid4()})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            obj, created = Case.objects.get_or_create(
                pk=form.cleaned_data["operation"],
                defaults={
                    "owner": request.user,
                    "team_id": request.user.team_id,
                    "title": form.cleaned_data["title"],
                    "client": form.cleaned_data["client"],
                },
            )
            if obj.owner_id != request.user.pk or obj.team_id != request.user.team_id:
                raise Http404
            if not created and (obj.title, obj.client) != (
                form.cleaned_data["title"],
                form.cleaned_data["client"],
            ):
                return blocked(
                    request, obj, "Ce formulaire a déjà créé une affaire avec un autre contenu."
                )
            if created:
                log(request.user, "Affaire ouverte", obj)
        if selection:
            return redirect(reverse("chiffrer", args=[obj.pk], query={"prestation": selection.pk}))
        return redirect(action or "affaire", pk=obj.pk)
    chooser = {"action": action}
    if selection:
        chooser["prestation"] = selection.pk
    return show(
        request,
        "form",
        nav="cases",
        title="Nouvelle affaire",
        sub=str(selection) if selection else "",
        back_url=reverse("affaires", query=chooser) if action else None,
        form=form,
        submit="Créer l’affaire",
        back="affaires",
    )


@login_required
def case_detail(request, pk):
    c = case_for(request, pk)
    u = request.user
    quotes = c.quotes.order_by("-number")
    current = c.requests.exclude(state="done").select_related("assignee", "estimated_by").first()
    individual = manager(u) or u.role == User.Role.ENGINEER
    may_read_estimate = manager(u) or bool(current and current.assignee_id == u.pk)
    can_work = (manager(u) or assigned(u, c)) and c.outcome == "open"
    events = c.events.all() if may_read_estimate else c.events.filter(internal_activity=False)
    return show(
        request,
        "case",
        nav="cases",
        case=c,
        quotes=quotes,
        current=current,
        delivered_handoffs=c.requests.filter(state=Support.State.DONE, source_quote__isnull=False)
        .order_by("-created", "-pk"),
        can_edit=can_edit(u, c),
        can_ask=sales(u) and c.owner_id == u.pk and c.outcome == "open" and not current,
        can_work=can_work,
        may_read_estimate=may_read_estimate,
        may_assign=manager(u),
        can_transition=can_work and bool(current),
        engineers=User.objects.filter(
            team=c.team, role=User.Role.ENGINEER, is_active=True
        ).order_by("username")
        if manager(u)
        else [],
        show_people=individual,
        activities=c.activities.select_related("person").order_by("-day", "-id")[:25]
        if individual
        else [],
        minutes=c.activities.aggregate(m=Sum("minutes"))["m"] or 0,
        events=events.order_by("-happened", "-pk")[:16],
        can_outcome=u.pk == c.owner_id or manager(u),
        outcomes=Case.Outcome.choices,
    )


@login_required
def queue(request):
    rows = Support.objects.filter(case__in=visible_cases(request.user)).select_related(
        "case", "assignee"
    )
    status = request.GET.get("etat", "active")
    if status == "active":
        rows = rows.exclude(state="done")
    elif status in Support.State.values:
        rows = rows.filter(state=status)
    return show(
        request,
        "queue",
        nav="queue",
        rows=page(request, rows.order_by("-created")),
        status=status,
        states=Support.State.choices,
    )


def questionnaire_summary(quote):
    snapshot = quote.snapshot
    return {
        "number": quote.number,
        "revision": quote.revision,
        "service": snapshot["service"],
        "reference": snapshot["reference"],
        "valuation": quote.valuation.strftime("%d/%m/%Y"),
        "answers": QuoteForm.answer_rows(quote.answers),
        "warnings": snapshot["warnings"],
        "price": snapshot["price"],
        "demo": snapshot.get("demo", False),
    }


@login_required
@require_http_methods(["GET", "POST"])
def ask(request, pk, qid=None):
    c = case_for(request, pk)
    if not sales(request.user) or c.owner_id != request.user.pk:
        raise PermissionDenied
    source = get_object_or_404(c.quotes, pk=qid) if qid else None
    if request.method == "GET":
        if c.outcome != Case.Outcome.OPEN or c.requests.exclude(state=Support.State.DONE).exists():
            return blocked(
                request, c, "Cette affaire est clôturée ou a déjà une demande d’appui active."
            )
        if not source:
            draft = c.quotes.filter(issued__isnull=True).first()
            if draft:
                return redirect("appui_devis", pk=c.pk, qid=draft.pk)

    initial = {"operation": uuid.uuid4()}
    if source:
        initial["quote_revision"] = source.revision
        verb = (
            "Qualifier les points ouverts"
            if source.snapshot["warnings"]
            else "Vérifier le chiffrage"
        )
        initial["brief"] = f"{verb} pour la prestation « {source.snapshot['service']} »."
    form = BriefForm(request.POST if request.method == "POST" else None, initial=initial)
    if source:
        form.fields["operation"].required = True
        form.fields["quote_revision"].required = True

    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            c = lock_case(request, pk)
            data = form.cleaned_data
            operation = data["operation"]
            prior = c.requests.filter(submission_id=operation).first() if operation else None
            if prior:
                if (
                    prior.brief != data["brief"]
                    or prior.due != data["due"]
                    or prior.source_quote_id != qid
                    or prior.handoff.get("revision") != data["quote_revision"]
                ):
                    return blocked(
                        request, c, "Cette demande a déjà été transmise avec un autre contenu."
                    )
                return redirect("affaire", pk=pk)
            if c.outcome != Case.Outcome.OPEN:
                return blocked(request, c, "L’affaire est clôturée.")
            if c.requests.exclude(state=Support.State.DONE).exists():
                if not operation and not source:
                    return redirect("affaire", pk=pk)
                return blocked(request, c, "Une demande d’appui est déjà active sur cette affaire.")
            item = form.save(commit=False)
            item.case = c
            item.submission_id = operation
            if source:
                source.refresh_from_db()
                if source.revision != data["quote_revision"]:
                    return blocked(
                        request,
                        c,
                        "Le chiffrage a changé. Vérifiez la nouvelle révision avant transmission.",
                    )
                item.source_quote = source
                item.handoff = questionnaire_summary(source)
            item.save()
            log(request.user, "Demande d’appui soumise", c)
        return redirect("affaire", pk=pk)
    return show(
        request,
        "support_form",
        nav="queue",
        case=c,
        form=form,
        handoff=questionnaire_summary(source) if source else None,
    )


@login_required
@require_POST
@transaction.atomic
def transition(request, pk):
    c = lock_case(request, pk)
    row = get_object_or_404(
        Support.objects.select_for_update(),
        case=c,
        pk=request.POST.get("request_id") if request.POST.get("request_id", "").isdigit() else None,
    )
    u = request.user
    action = request.POST.get("action")
    if not manager(u) and not (assigned(u, c) and row.assignee_id == u.pk):
        raise PermissionDenied
    if (
        c.outcome != "open"
        or str(row.revision) != request.POST.get("revision")
        or row.state == "done"
    ):
        return blocked(request, c, "La demande a changé. Recharge la fiche avant de poursuivre.")
    note = request.POST.get("note", "").strip()[:250]
    if action == "assign":
        if not manager(u):
            raise PermissionDenied
        person = get_object_or_404(
            User,
            pk=request.POST.get("person") if request.POST.get("person", "").isdigit() else None,
            team=c.team,
            role=User.Role.ENGINEER,
            is_active=True,
        )
        row.assignee = person
        row.state = "assigned"
        row.note = ""
        label = f"Demande affectée à {person.label}"
    else:
        routes = {
            ("assigned", "start"): "study",
            ("study", "wait"): "wait",
            ("wait", "resume"): "study",
            ("study", "deliver"): "done",
        }
        target = routes.get((row.state, action))
        if not target:
            return blocked(request, c, "Cette transition ne s’applique plus à la demande.")
        if target in ("wait", "done") and not note:
            return blocked(request, c, "Renseigner le motif d’attente ou le livrable.")
        row.state = target
        row.note = note
        label = f"Demande · {row.get_state_display()}"
        if note:
            label += f" · {note}"
    row.revision += 1
    row.save()
    log(u, label[:220], c)
    return redirect("affaire", pk=c.pk)


@login_required
@require_http_methods(["GET", "POST"])
def activity(request, pk):
    c = case_for(request, pk)
    if not manager(request.user) and not assigned(request.user, c):
        raise PermissionDenied
    form = ActivityForm(request.POST or None, initial={"operation": uuid.uuid4()})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            c = lock_case(request, pk)
            if c.outcome != "open" or not (manager(request.user) or assigned(request.user, c)):
                raise PermissionDenied
            obj, created = Activity.objects.get_or_create(
                token=form.cleaned_data["operation"],
                defaults={
                    "case": c,
                    "person": request.user,
                    **{k: form.cleaned_data[k] for k in ("kind", "day", "minutes", "note")},
                },
            )
            if obj.case_id != c.pk or obj.person_id != request.user.pk:
                raise PermissionDenied
            if not created and any(
                getattr(obj, key) != form.cleaned_data[key]
                for key in ("kind", "day", "minutes", "note")
            ):
                return blocked(
                    request,
                    c,
                    "Cette saisie de temps a déjà été enregistrée avec d’autres valeurs.",
                )
            if created:
                log(request.user, "Activité AV enregistrée", c)
        return redirect("affaire", pk=pk)
    return show(
        request,
        "form",
        nav="cases",
        title="Saisir une activité",
        sub=c.title,
        form=form,
        submit="Enregistrer le temps",
        case=c,
    )


@login_required
@require_POST
@transaction.atomic
def outcome(request, pk):
    c = lock_case(request, pk)
    if request.user.pk != c.owner_id and not manager(request.user):
        raise PermissionDenied
    status = request.POST.get("outcome")
    if status not in Case.Outcome.values:
        return blocked(request, c, "Issue inconnue.")
    if c.outcome != request.POST.get("previous"):
        return blocked(request, c, "L’issue a changé depuis l’ouverture de la fiche.")
    if status != "open" and c.requests.exclude(state="done").exists():
        return blocked(request, c, "Livrer la demande d’appui active avant de clôturer l’affaire.")
    if status != c.outcome:
        c.outcome = status
        c.save(update_fields=["outcome"])
        log(request.user, "Issue commerciale · " + c.get_outcome_display(), c)
    return redirect("affaire", pk=pk)


@login_required
def catalog(request):
    today = timezone.localdate()
    latest = Tariff.objects.filter(service_id=OuterRef("pk"), since__lte=today).order_by(
        "-since", "-id"
    )
    services = (
        Service.objects.filter(active=True)
        .annotate(
            unit_price=Subquery(latest.values("sell_unit")[:1]),
            available_since=Subquery(latest.values("since")[:1]),
        )
        .order_by("name", "pk")
    )
    search = request.GET.get("q", "").strip()[:100]
    for term in search.split():
        services = services.filter(
            Q(code__icontains=term) | Q(name__icontains=term)
            | Q(description__icontains=term) | Q(search_terms__icontains=term)
        )
    return show(
        request, "catalog", nav="catalog", rows=page(request, services),
        catalog_search=search, may_create=sales(request.user),
    )


@login_required
@require_http_methods(["GET", "POST"])
def quote_edit(request, pk):
    c = case_for(request, pk)
    if not can_edit(request.user, c):
        raise PermissionDenied
    selection = catalog_selection(request) if request.method == "GET" and sales(request.user) else None
    draft = c.quotes.filter(issued__isnull=True).select_related("service").first()
    prior = draft or c.quotes.order_by("-number").first()
    if selection and not draft and prior and prior.service_id != selection.pk:
        prior = None
    initial = (
        dict(
            prior.answers,
            service=prior.service_id,
            valuation=prior.valuation if draft else timezone.localdate(),
        )
        if prior
        else {}
    )
    if selection and not draft:
        initial["service"] = selection.pk
    initial["revision"] = draft.revision if draft else 0
    initial["draft_id"] = draft.pk if draft else None
    intent = request.POST.get("intent", "save")
    partial = intent in ("draft", "handoff")
    if intent == "handoff" and not sales(request.user):
        raise PermissionDenied
    form = QuoteForm(
        request.POST if request.method == "POST" else None, initial=initial, partial=partial
    )
    preview = None
    simulate = request.method == "POST" and intent == "preview"
    wants_json = simulate and request.headers.get("Accept") == "application/json"
    if simulate:
        if form.is_valid():
            clean = form.cleaned_data
            try:
                totals = price(clean["service"], clean["valuation"], inputs(clean))
                preview = {k: totals[k] for k in ("price", "sales", "warnings", "demo")}
            except ValidationError as e:
                form.add_error("service", e)
        if wants_json:
            return JsonResponse(
                preview if preview else {"errors": form.errors.get_json_data()},
                status=200 if preview else 422,
            )
    elif request.method == "POST" and form.is_valid():
        clean = form.cleaned_data
        with transaction.atomic():
            c = lock_case(request, pk)
            if not can_edit(request.user, c):
                raise PermissionDenied
            draft = c.quotes.filter(issued__isnull=True).first()
            if (draft.revision if draft else 0) != clean["revision"] or (
                draft.pk if draft else None
            ) != clean["draft_id"]:
                return blocked(
                    request,
                    c,
                    "Un autre utilisateur a modifié le brouillon. Relis la dernière version avant de saisir à nouveau.",
                )
            a = inputs(clean)
            missing = [form.fields[name].label for name, value in a.items() if value is None]
            try:
                snapshot = draft_snapshot(clean["service"], clean["valuation"], a, missing, partial)
            except ValidationError as e:
                form.add_error("service", e)
            else:
                if not draft:
                    last = c.quotes.order_by("-number").first()
                    draft = Quote(case=c, number=(last.number if last else 0) + 1, revision=0)
                draft.revision += 1
                draft.service = clean["service"]
                draft.valuation = clean["valuation"]
                draft.answers = a
                draft.snapshot = snapshot
                draft.save()
                log(
                    request.user,
                    f"Chiffrage V{draft.number} enregistré · révision {draft.revision}",
                    c,
                )
                if intent == "handoff":
                    if c.requests.exclude(state=Support.State.DONE).exists():
                        messages.info(
                            request,
                            "Brouillon enregistré. Une demande d’appui est déjà active sur l’affaire.",
                        )
                        return redirect("affaire", pk=c.pk)
                    return redirect("appui_devis", pk=c.pk, qid=draft.pk)
                return redirect("devis", pk=c.pk, qid=draft.pk)
    return show(
        request,
        "questionnaire",
        nav="cases",
        case=c,
        form=form,
        draft=draft,
        preview=preview,
        other_selection=selection if draft and selection and draft.service_id != selection.pk else None,
        may_handoff=sales(request.user)
        and not c.requests.exclude(state=Support.State.DONE).exists(),
        has_catalog=Service.objects.filter(active=True).exists(),
    )


@login_required
def quote_view(request, pk, qid):
    c = case_for(request, pk)
    q = get_object_or_404(Quote, case=c, pk=qid)
    u = request.user
    s = q.snapshot
    permissions = {
        "can_edit": can_edit(u, c) and not q.issued,
        "can_ask": sales(u)
        and c.outcome == "open"
        and not c.requests.exclude(state="done").exists(),
    }
    if q.incomplete:
        return show(
            request,
            "incomplete_quote",
            nav="cases",
            case=c,
            quote=q,
            summary=questionnaire_summary(q),
            **permissions,
        )
    return show(
        request,
        "quote",
        nav="cases",
        case=c,
        quote=q,
        sale=s["sales"],
        notes=s["notes"],
        price=s["price"],
        service=s["service"],
        reference=s["reference"],
        demo=s["demo"],
        warnings=s["warnings"],
        costs=s if u.read_cost else None,
        margin=s["margin"] if u.read_margin else None,
        can_issue=can_issue(u, c) and not q.issued and not s["warnings"],
        **permissions,
    )


@login_required
@require_POST
@transaction.atomic
def issue(request, pk, qid):
    c = lock_case(request, pk)
    q = get_object_or_404(Quote.objects.select_for_update(), case=c, pk=qid)
    if not can_issue(request.user, c):
        raise PermissionDenied
    if q.issued:
        return redirect("devis", pk=c.pk, qid=q.pk)
    if str(q.revision) != request.POST.get("revision"):
        return blocked(request, c, "Le brouillon a été modifié. Vérifier la révision à remettre.")
    if q.incomplete:
        return blocked(request, c, "Complétez le questionnaire et recalculez le prix avant la remise.")
    if not q.service.active:
        return blocked(request, c, "La prestation a été retirée. Actualiser le brouillon.")
    try:
        current = price(q.service, q.valuation, q.answers)
    except ValidationError:
        return blocked(request, c, "Le tarif applicable a changé. Recalculer le brouillon.")
    if q.snapshot != current or current["warnings"]:
        return blocked(
            request, c, "Le dossier doit être complété ou son barème actualisé avant remise."
        )
    q.issued = timezone.now()
    q.issued_by = request.user
    q.pdf = render_offer(c, q, timezone.localdate())
    q.revision += 1
    q.save(update_fields=["issued", "issued_by", "pdf", "revision"])
    log(request.user, f"Remise client enregistrée · offre V{q.number}", c)
    return redirect("devis", pk=c.pk, qid=q.pk)


@login_required
@require_GET
def download(request, pk, qid):
    c = case_for(request, pk)
    q = get_object_or_404(Quote, case=c, pk=qid, issued__isnull=False)
    response = HttpResponse(bytes(q.pdf), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{c.ref}-V{q.number}.pdf"'
    return response
