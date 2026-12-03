from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.urls import path, reverse_lazy
from atelier import administration as a, pilotage, views as v

urlpatterns = [
    path("", v.home, name="accueil"),
    path("sante/", v.health, name="sante"),
    path(
        "connexion/",
        LoginView.as_view(template_name="atelier/login.html", redirect_authenticated_user=True),
        name="login",
    ),
    path("deconnexion/", LogoutView.as_view(), name="logout"),
    path(
        "mon-compte/mot-de-passe/",
        PasswordChangeView.as_view(
            template_name="atelier/pwd.html", success_url=reverse_lazy("accueil")
        ),
        name="password",
    ),
    path("affaires/", v.cases_view, name="affaires"),
    path("affaires/nouvelle/", v.new_case, name="nouvelle_affaire"),
    path("affaires/<uuid:pk>/", v.case_detail, name="affaire"),
    path("affaires/<uuid:pk>/appui/", v.ask, name="appui"),
    path("affaires/<uuid:pk>/transition/", v.transition, name="transition"),
    path("affaires/<uuid:pk>/activite/", v.activity, name="activite"),
    path("affaires/<uuid:pk>/issue/", v.outcome, name="issue"),
    path("pilotage/", pilotage.dashboard, name="pilotage"),
    path("affaires/<uuid:pk>/appuis/<int:sid>/reste-a-faire/", pilotage.estimate, name="reste_a_faire"),
    path("demandes/", v.queue, name="demandes"),
    path("catalogue/", v.catalog, name="catalogue"),
    path("affaires/<uuid:pk>/chiffrer/", v.quote_edit, name="chiffrer"),
    path("affaires/<uuid:pk>/devis/<uuid:qid>/", v.quote_view, name="devis"),
    path("affaires/<uuid:pk>/devis/<uuid:qid>/appui/", v.ask, name="appui_devis"),
    path("affaires/<uuid:pk>/devis/<uuid:qid>/remettre/", v.issue, name="remettre"),
    path("affaires/<uuid:pk>/devis/<uuid:qid>/document/", v.download, name="pdf"),
    path("administration/", a.console, name="administration"),
    path("administration/comptes/", a.users, name="comptes"),
    path("administration/comptes/nouveau/", a.member, name="nouveau_compte"),
    path("administration/comptes/<int:pk>/", a.member, name="compte"),
    path("administration/equipes/", a.teams, name="equipes"),
    path("administration/journal/", a.journal, name="journal"),
    path("administration/catalogue/", a.catalog_admin, name="admin_catalogue"),
    path("administration/catalogue/<str:kind>/", a.catalog_form, name="ref_create"),
    path("administration/catalogue/<str:kind>/<int:pk>/", a.catalog_form, name="ref_edit"),
]
