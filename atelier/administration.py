from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_http_methods
from .access import guard
from .models import User, Team, Trade, Service, Tariff, FeeRate, Event
from .forms import UserForm, TeamForm, TradeForm, ServiceForm, TariffForm, RateForm
from .services import log
from .views import show, page

admin_only = guard(lambda u: u.is_portal_admin)
catalog_only = guard(lambda u: u.manages_catalog)


@admin_only
def console(request):
    return show(
        request,
        "admin",
        nav="admin",
        users=User.objects.order_by("username")[:8],
        total=User.objects.count(),
        active=User.objects.filter(is_active=True).count(),
        teams=Team.objects.count(),
        services=Service.objects.filter(active=True).count(),
        events=Event.objects.filter(case__isnull=True)
        .select_related("actor")
        .order_by("-happened")[:6],
    )


@admin_only
def users(request):
    q = request.GET.get("q", "").strip()[:100]
    members = User.objects.select_related("team").order_by("username")
    if q:
        members = members.filter(
            Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q)
        )
    return show(request, "users", nav="admin", rows=page(request, members), q=q)


@admin_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def member(request, pk=None):
    if request.method == "POST":
        # Sérialise les changements de droits pour éviter deux retraits simultanés.
        list(
            User.objects.select_for_update()
            .filter(Q(role="admin") | Q(is_superuser=True))
            .order_by("pk")
        )
        if (
            not User.objects.filter(pk=request.user.pk, is_active=True)
            .filter(Q(role="admin") | Q(is_superuser=True))
            .exists()
        ):
            raise PermissionDenied
    obj = get_object_or_404(User, pk=pk) if pk else None
    if obj and obj.is_superuser and not request.user.is_superuser:
        raise PermissionDenied
    was_root = bool(obj and obj.is_superuser)
    form = UserForm(request.POST or None, instance=obj)
    if was_root:
        form.fields["role"].disabled = True
    if request.method == "POST" and form.is_valid():
        clean = form.cleaned_data
        if (
            obj
            and obj.pk == request.user.pk
            and (not clean["is_active"] or (not was_root and clean["role"] != "admin"))
        ):
            form.add_error(
                None,
                "Conserver votre propre accès administrateur. Utiliser un autre administrateur pour le transférer.",
            )
        else:
            changed = sorted(
                set(form.changed_data).intersection(
                    {
                        "role",
                        "team",
                        "is_active",
                        "read_cost",
                        "read_margin",
                        "edit_catalog",
                        "password",
                    }
                )
            )
            u = form.save(commit=False)
            if obj and changed:
                u.session_epoch += 1
            u.save()
            if u.pk == request.user.pk:
                update_session_auth_hash(request, u)
            names = {
                "role": "profil",
                "team": "équipe",
                "is_active": "activation",
                "read_cost": "droit sur les coûts",
                "read_margin": "droit sur les marges",
                "edit_catalog": "droit sur le catalogue",
                "password": "mot de passe réinitialisé",
            }
            label = "Compte créé" if not obj else "Compte modifié"
            log(
                request.user,
                f"{label} · {u.username}"
                + (" · " + ", ".join(names[k] for k in changed) if obj and changed else ""),
            )
            messages.success(request, "Le compte est enregistré.")
            return redirect("comptes")
    return show(
        request,
        "form",
        nav="admin",
        title="Modifier le compte" if obj else "Nouveau compte",
        form=form,
        submit="Enregistrer le compte",
        back="comptes",
        wide=True,
    )


@admin_only
def journal(request):
    events = Event.objects.filter(case__isnull=True).select_related("actor").order_by("-happened")
    return show(request, "journal", nav="admin", rows=page(request, events))


@admin_only
@require_http_methods(["GET", "POST"])
def teams(request):
    form = TeamForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            obj = form.save()
            log(request.user, "Équipe créée · " + obj.name)
        return redirect("equipes")
    return show(request, "teams", nav="admin", form=form, items=Team.objects.order_by("name"))


@catalog_only
def catalog_admin(request):
    return show(
        request,
        "catalog_admin",
        nav="admin" if request.user.is_portal_admin else "catalog",
        items=Service.objects.order_by("code"),
        rates=FeeRate.objects.select_related("trade").order_by("-since", "-id")[:40],
        tariffs=Tariff.objects.select_related("service").order_by("-since", "-id")[:40],
        trades=Trade.objects.order_by("name"),
    )


EDITORS = {
    "prestation": (ServiceForm, "Nouvelle prestation", "Créer la prestation"),
    "metier": (TradeForm, "Nouveau métier", "Créer le métier"),
    "tarif": (TariffForm, "Publier un tarif", "Publier le tarif"),
    "taux": (RateForm, "Publier un taux métier", "Publier le taux"),
}


@catalog_only
@require_http_methods(["GET", "POST"])
def catalog_form(request, kind, pk=None):
    from django.http import Http404

    if kind not in EDITORS or (pk and kind != "prestation"):
        raise Http404
    form_cls, title, button = EDITORS[kind]
    obj = get_object_or_404(Service, pk=pk) if pk else None
    initial = {}
    if kind == "tarif" and request.GET.get("copier", "").isdigit():
        t = get_object_or_404(Tariff, pk=request.GET["copier"])
        from django.forms.models import model_to_dict

        initial = model_to_dict(t, exclude=["id", "since", "source"])
    form = form_cls(request.POST or None, instance=obj, initial=initial)
    if obj:
        form.fields["code"].disabled = True
        title = "Modifier la prestation"
        button = "Enregistrer la prestation"
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            item = form.save()
            if kind == "tarif":
                label = f"Tarif publié · {item.service.code} · n° {item.pk}"
            elif kind == "taux":
                label = f"Taux métier publié · {item.trade.name} · n° {item.pk}"
            elif kind == "metier":
                label = f"Métier créé · {item.name}"
            else:
                label = f"Prestation enregistrée · {item.code}"
            log(request.user, label)
        messages.success(request, "Le référentiel a été enregistré.")
        return redirect("admin_catalogue")
    return show(
        request,
        "form",
        nav="admin" if request.user.is_portal_admin else "catalog",
        form=form,
        title=title,
        submit=button,
        back="admin_catalogue",
        wide=kind == "tarif",
        sub={
            "tarif": "Les chiffrages remis conservent leurs montants. À date d’effet égale, la dernière publication s’applique aux nouveaux calculs.",
            "taux": "Le taux porte exclusivement sur la main-d’œuvre interne du métier. À date d’effet égale, la publication la plus récente s’applique.",
        }.get(kind),
    )
