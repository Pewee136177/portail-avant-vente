from datetime import timedelta
from threading import Barrier, Thread
from unittest import skipUnless
from django.core.management import call_command
from django.db import close_old_connections, connection, connections
from django.test import TestCase, TransactionTestCase, Client
from django.urls import reverse
from django.utils import timezone
from .models import Team, User, Case, Quote, Activity, Service, Tariff, FeeRate, Event, Trade
from .services import price
import uuid


def sample_data():
    call_command("init_portail", "--demo", verbosity=0)
    team = Team.objects.first()
    persons = {}
    for role in ["admin", "sales", "engineer", "manager", "director"]:
        persons[role] = User.objects.create_user(username="u_" + role, role=role, team=team)
    persons["admin"].edit_catalog = True
    persons["admin"].save()
    case = Case.objects.create(
        title="Déploiement pilote", client="Société témoin", team=team, owner=persons["sales"]
    )
    return persons, case


def answers(**extra):
    return {
        "units": 12,
        "outsourced": 4,
        "sites": 2,
        "visits": 2,
        "pilot": "internal",
        "hours": "2.00",
        "supplies": "provider",
        "travel": "included",
        "schedule": "standard",
        "acceptance": "us",
        **extra,
    }


class PortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.persons, cls.case = sample_data()
        cls.service = Service.objects.get(code="DEP-POSTE")

    def setUp(self):
        self.client.force_login(self.persons["sales"])

    def path(self, name, quote=None):
        args = [self.case.pk]
        if quote:
            args.append(quote.pk)
        return reverse(name, args=args)

    def payload(self, **change):
        return {
            **answers(),
            "service": self.service.pk,
            "valuation": str(timezone.localdate()),
            "revision": 0,
            **change,
        }

    def draft(self):
        r = self.client.post(self.path("chiffrer"), self.payload())
        self.assertEqual(r.status_code, 302)
        return self.case.quotes.get()

    def test_internal_basis_mixed_and_partner_increase(self):
        day = timezone.localdate()
        original = price(self.service, day, answers())
        self.assertEqual(
            [original[k] for k in ("basis", "direct", "fee_total", "cost", "price", "margin")],
            ["450.00", "750.00", "50.00", "800.00", "1000.00", "200.00"],
        )
        t = Tariff.objects.get()
        t.pk = None
        t.partner = 90
        t.save()
        changed = price(self.service, day, answers())
        self.assertEqual(
            [changed[k] for k in ("basis", "fee_total", "cost", "price", "margin")],
            ["450.00", "50.00", "920.00", "1000.00", "80.00"],
        )

    def test_entirely_outsourced_even_coordination(self):
        s = price(self.service, timezone.localdate(), answers(outsourced=12, pilot="partner"))
        self.assertEqual(s["basis"], "0.00")
        self.assertEqual(s["fee_total"], "0.00")
        self.assertEqual(s["cost"], "900.00")

    def test_only_internal_pilot_is_eligible(self):
        s = price(self.service, timezone.localdate(), answers(outsourced=12))
        self.assertEqual(s["basis"], "90.00")
        self.assertEqual(s["fee_total"], "10.00")

    def test_multiple_trades_and_explicit_zero(self):
        t = Tariff.objects.get()
        m = Trade.objects.create(name="Pilotage")
        FeeRate.objects.create(trade=m, percent=20, method="add", source="Test")
        t.pk = None
        t.pilot_trade = m
        t.save()
        s = price(self.service, timezone.localdate(), answers())
        self.assertEqual(s["fee_total"], "58.00")
        self.assertEqual(len(s["fees"]), 2)
        FeeRate.objects.create(trade=m, percent=0, method="add", source="Test")
        self.assertEqual(price(self.service, timezone.localdate(), answers())["fee_total"], "40.00")

    def test_missing_rate_blocks_issue_but_not_full_subcontract(self):
        FeeRate.objects.all().delete()
        q = self.draft()
        self.assertIsNone(q.snapshot["cost"])
        self.assertEqual(
            self.client.post(self.path("remettre", q), {"revision": 1}).status_code, 409
        )
        s = price(self.service, timezone.localdate(), answers(outsourced=12, pilot="partner"))
        self.assertFalse(s["warnings"])

    def test_simulation_has_no_internal_cost_or_write(self):
        r = self.client.post(
            self.path("chiffrer"), self.payload(intent="preview"), HTTP_ACCEPT="application/json"
        )
        self.assertEqual(set(r.json()), {"sales", "price", "warnings", "demo"})
        self.assertEqual(r.json()["price"], "1000.00")
        self.assertNotContains(r, "750.00")
        self.assertFalse(Quote.objects.exists())
        invalid = self.client.post(
            self.path("chiffrer"),
            self.payload(outsourced=13, intent="preview"),
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(invalid.status_code, 422)

    def test_questionnaire_no_javascript(self):
        r = self.client.post(self.path("chiffrer"), self.payload(intent="preview"))
        self.assertContains(r, "Simulation HT")
        self.assertContains(r, "1 000,00")
        self.assertFalse(Quote.objects.exists())

    def test_snapshot_change_before_and_after_issue(self):
        q = self.draft()
        FeeRate.objects.create(
            trade=Trade.objects.first(), percent=20, method="add", source="Révision"
        )
        self.assertEqual(
            self.client.post(self.path("remettre", q), {"revision": 1}).status_code, 409
        )
        self.client.post(self.path("chiffrer"), self.payload(revision=1, draft_id=q.pk))
        q.refresh_from_db()
        self.assertEqual(q.snapshot["fee_total"], "90.00")
        self.client.post(self.path("remettre", q), {"revision": 2})
        q.refresh_from_db()
        pdf = bytes(q.pdf)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        FeeRate.objects.create(
            trade=Trade.objects.first(), percent=35, method="add", source="Nouveau"
        )
        self.assertEqual(self.client.get(self.path("pdf", q)).content, pdf)
        self.client.post(self.path("remettre", q), {"revision": 2})
        self.assertEqual(Event.objects.filter(label__startswith="Remise client").count(), 1)
        self.client.post(self.path("chiffrer"), self.payload())
        self.assertEqual(self.case.quotes.count(), 2)
        self.assertEqual(self.case.quotes.get(number=2).snapshot["fee_total"], "157.50")

    def test_same_revision_different_draft_identity_is_refused(self):
        old = self.draft()
        self.client.post(self.path("remettre", old), {"revision": 1})
        self.client.post(self.path("chiffrer"), self.payload())
        latest = self.case.quotes.get(number=2)
        r = self.client.post(
            self.path("chiffrer"), self.payload(revision=1, draft_id=old.pk, units=20)
        )
        self.assertEqual(r.status_code, 409)
        latest.refresh_from_db()
        self.assertEqual(latest.answers["units"], 12)

    def test_retired_service_and_unresolved_conditions(self):
        q = self.draft()
        self.service.active = False
        self.service.save()
        self.assertEqual(
            self.client.post(self.path("remettre", q), {"revision": 1}).status_code, 409
        )
        self.service.active = True
        self.service.save()
        self.client.post(
            self.path("chiffrer"), self.payload(revision=1, draft_id=q.pk, schedule="special")
        )
        self.assertEqual(
            self.client.post(self.path("remettre", q), {"revision": 2}).status_code, 409
        )

    def test_scopes_and_admin_are_enforced_by_server(self):
        q = self.draft()
        stranger = User.objects.create_user(
            "elsewhere", role="manager", team=Team.objects.create(name="Autre")
        )
        for user in [stranger, self.persons["admin"], self.persons["engineer"]]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.path("affaire")).status_code, 404)
            self.assertEqual(self.client.get(self.path("devis", q)).status_code, 404)
        self.client.force_login(self.persons["director"])
        self.assertEqual(self.client.get(self.path("affaire")).status_code, 200)
        self.assertEqual(
            self.client.post(self.path("remettre", q), {"revision": 1}).status_code, 403
        )
        self.assertEqual(self.client.get(reverse("administration")).status_code, 403)

    def test_financial_projection(self):
        q = self.draft()
        r = self.client.get(self.path("devis", q))
        self.assertNotContains(r, "Coûts de réalisation")
        self.assertNotContains(r, "Marge prévisionnelle")
        u = self.persons["sales"]
        u.read_margin = True
        u.save()
        r = self.client.get(self.path("devis", q))
        self.assertContains(r, "Marge prévisionnelle")
        self.assertNotContains(r, "Coûts de réalisation")
        u.read_cost = True
        u.save()
        self.assertContains(self.client.get(self.path("devis", q)), "Coûts de réalisation")

    def test_support_path_and_time_not_sold_hours(self):
        self.client.post(self.path("appui"), {"brief": "Étude des accès", "due": ""})
        self.client.post(self.path("appui"), {"brief": "Copie du clic", "due": ""})
        r = self.case.requests.get()
        self.client.force_login(self.persons["manager"])
        self.client.post(
            self.path("transition"),
            {
                "request_id": r.pk,
                "revision": 1,
                "action": "assign",
                "person": self.persons["engineer"].pk,
            },
        )
        self.client.force_login(self.persons["engineer"])
        self.client.post(
            self.path("transition"), {"request_id": r.pk, "revision": 2, "action": "start"}
        )
        token = uuid.uuid4()
        for _ in range(2):
            self.client.post(
                self.path("activite"),
                {
                    "operation": token,
                    "day": timezone.localdate(),
                    "kind": "etude",
                    "minutes": 45,
                    "note": "Visites",
                },
            )
        self.assertEqual(Activity.objects.count(), 1)
        self.assertEqual(Activity.objects.get().minutes, 45)
        self.assertEqual(
            self.client.post(
                self.path("transition"),
                {"request_id": r.pk, "revision": 3, "action": "deliver", "note": "Synthèse remise"},
            ).status_code,
            302,
        )
        r.refresh_from_db()
        self.assertEqual(r.state, "done")

    def test_dashboard_only_last_issued(self):
        q = self.draft()
        self.client.post(self.path("remettre", q), {"revision": 1})
        self.client.post(self.path("chiffrer"), self.payload(units=13))
        q2 = self.case.quotes.get(number=2)
        self.assertContains(self.client.get(reverse("accueil")), "1 000,00")
        self.client.post(self.path("remettre", q2), {"revision": 1})
        home = self.client.get(reverse("accueil"))
        self.assertContains(home, "1 070,00")
        self.assertNotContains(home, "2 070,00")

    def test_portfolio_filters_apply_to_visible_open_cases_and_active_support(self):
        today = timezone.localdate()
        partner = User.objects.create_user(username="autre", role="sales", team=self.case.team)
        other = Case.objects.create(client="Autre client", title="Autre dossier", owner=partner, team=self.case.team)
        self.case.requests.create(state="done", due=today)
        self.case.requests.create(state="queued", due=today + timedelta(days=10))
        other.requests.create(state="wait", assignee=self.persons["engineer"], due=today + timedelta(days=11))
        for key in ("all", "upcoming", "unassigned"):
            page = self.client.get(reverse("accueil"), {"filtre": key})
            self.assertEqual(list(page.context["rows"]), [self.case])
            self.assertEqual([n for _, _, n in page.context["filters"]], [1, 1, 1, 0])
        self.client.force_login(self.persons["manager"])
        page = self.client.get(reverse("accueil"), {"filtre": "waiting"})
        self.assertEqual(list(page.context["rows"]), [other])
        self.assertEqual([n for _, _, n in page.context["filters"]], [2, 1, 1, 1])
        self.client.force_login(self.persons["engineer"])
        page = self.client.get(reverse("accueil"), {"filtre": "upcoming"})
        self.assertEqual(list(page.context["rows"]), [self.case])

    def test_sales_shortcuts_select_only_eligible_cases(self):
        cases_url = reverse("affaires")
        self.assertContains(self.client.get(cases_url, {"action": "chiffrer"}), self.path("chiffrer"))
        self.assertContains(self.client.get(cases_url, {"action": "appui"}), self.path("appui"))
        self.case.requests.create(state="queued")
        selection = self.client.get(cases_url, {"action": "appui", "etat": "won"})
        self.assertNotContains(selection, self.case.title)
        self.assertContains(self.client.get(cases_url, {"action": "chiffrer"}), self.path("chiffrer"))
        self.client.force_login(self.persons["director"])
        selection = self.client.get(cases_url, {"action": "chiffrer"})
        self.assertNotContains(selection, self.path("chiffrer"))
        self.assertContains(selection, self.path("affaire"))

    def test_new_case_continues_to_selected_workflow(self):
        for action in ("appui", "chiffrer", "inconnu"):
            case_id = uuid.uuid4()
            params = {"operation": case_id, "client": "Client", "title": "Pilote"}
            response = self.client.post(reverse("nouvelle_affaire") + "?action=" + action, params)
            self.assertRedirects(response, reverse("affaire" if action == "inconnu" else action, args=[case_id]))

    def test_admin_users_catalog_and_no_self_lockout(self):
        admin = self.persons["admin"]
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse("administration")), "Comptes utilisateurs")
        for route in ["comptes", "equipes", "journal", "admin_catalogue"]:
            self.assertEqual(self.client.get(reverse(route)).status_code, 200)
        for kind in ["metier", "prestation", "taux", "tarif"]:
            self.assertEqual(self.client.get(reverse("ref_create", args=[kind])).status_code, 200)
        args = {
            "username": admin.username,
            "role": "sales",
            "team": admin.team_id,
            "password": "",
            "is_active": "on",
        }
        self.client.post(reverse("compte", args=[admin.pk]), args)
        admin.refresh_from_db()
        self.assertEqual(admin.role, "admin")
        self.client.post(
            reverse("ref_create", args=["taux"]),
            {
                "trade": Trade.objects.first().pk,
                "since": timezone.localdate(),
                "percent": "12",
                "method": "add",
                "source": "Validation de test",
            },
        )
        self.assertTrue(FeeRate.objects.filter(percent=12, method="add").exists())

    def test_admin_revokes_session_even_after_reactivation(self):
        acc = self.persons["sales"]
        other = Client()
        other.force_login(acc)
        self.client.force_login(self.persons["admin"])
        data = {"username": acc.username, "team": acc.team_id, "role": "sales", "password": ""}
        self.client.post(reverse("compte", args=[acc.pk]), data)
        self.client.post(reverse("compte", args=[acc.pk]), {**data, "is_active": "on"})
        self.assertRedirects(
            other.get(reverse("affaires")),
            reverse("login") + "?next=/affaires/",
            fetch_redirect_response=False,
        )

    def test_idempotent_seed_and_case(self):
        call_command("init_portail", "--demo", verbosity=0)
        self.assertEqual(Tariff.objects.count(), 1)
        args = {"client": "Essai", "title": "Pilote", "operation": uuid.uuid4()}
        self.client.post(reverse("nouvelle_affaire"), args)
        self.client.post(reverse("nouvelle_affaire"), args)
        self.assertEqual(Case.objects.filter(title="Pilote").count(), 1)

    def test_case_token_conflict(self):
        token = uuid.uuid4()
        self.client.post(
            reverse("nouvelle_affaire"), {"client": "A", "title": "Titre A", "operation": token}
        )
        r = self.client.post(
            reverse("nouvelle_affaire"), {"client": "B", "title": "Titre B", "operation": token}
        )
        self.assertEqual(r.status_code, 409)
        self.assertEqual(Case.objects.get(pk=token).client, "A")

    def test_date_of_rates_and_travel_outside_basis(self):
        from datetime import timedelta

        trade = Trade.objects.first()
        FeeRate.objects.create(
            trade=trade,
            percent=60,
            method="add",
            since=timezone.localdate() + timedelta(days=1),
            source="Futur",
        )
        s = price(self.service, timezone.localdate(), answers(travel="extra"))
        self.assertEqual(s["basis"], "450.00")
        self.assertEqual(s["fee_total"], "50.00")
        self.assertEqual(s["direct"], "790.00")
        self.assertEqual(s["price"], "1050.00")

    def test_catalogue_permissions_and_directory_separation(self):
        u = self.persons["sales"]
        self.assertEqual(self.client.get(reverse("admin_catalogue")).status_code, 403)
        u.edit_catalog = True
        u.save()
        self.assertEqual(self.client.get(reverse("admin_catalogue")).status_code, 200)
        self.assertEqual(self.client.get(reverse("comptes")).status_code, 403)

    def test_login_csrf_and_download_grants(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.persons["sales"])
        self.assertEqual(client.post(self.path("chiffrer"), self.payload()).status_code, 403)
        q = self.draft()
        self.client.post(self.path("remettre", q), {"revision": 1})
        outsider = User.objects.create_user("autre", role="sales", team=self.case.team)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(self.path("pdf", q)).status_code, 404)


@skipUnless(connection.vendor == "postgresql", "Vérification du verrou PostgreSQL")
class SimultaneousIssueTest(TransactionTestCase):
    def test_two_requests_one_issuance(self):
        people, c = sample_data()
        service = Service.objects.first()
        q = Quote.objects.create(
            case=c,
            number=1,
            service=service,
            valuation=timezone.localdate(),
            answers=answers(),
            snapshot=price(service, timezone.localdate(), answers()),
        )
        barrier = Barrier(2)
        statuses = []
        faults = []

        def attempt():
            try:
                close_old_connections()
                cl = Client()
                cl.force_login(User.objects.get(pk=people["sales"].pk))
                barrier.wait(timeout=10)
                statuses.append(
                    cl.post(reverse("remettre", args=[c.pk, q.pk]), {"revision": 1}).status_code
                )
            except Exception as e:
                faults.append(repr(e))
            finally:
                connections.close_all()

        threads = [Thread(target=attempt) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertFalse(faults, faults)
        self.assertEqual(statuses, [302, 302])
        self.assertEqual(Event.objects.filter(case=c, label__startswith="Remise client").count(), 1)
