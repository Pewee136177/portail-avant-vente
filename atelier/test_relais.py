import uuid
from datetime import timedelta
from threading import Barrier, Thread
from unittest import skipUnless

from django.db import close_old_connections, connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Case, Event, Quote, Service, Support, Tariff, Team, User
from .services import price
from .tests import answers, sample_data


class HandoffTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users, cls.case = sample_data()
        cls.service = Service.objects.get(code="DEP-POSTE")

    def setUp(self):
        self.client.force_login(self.users["sales"])
        self.edit = reverse("chiffrer", args=[self.case.pk])

    def payload(self, **changes):
        return {
            **answers(),
            "service": self.service.pk,
            "valuation": timezone.localdate().isoformat(),
            "revision": 0,
            **changes,
        }

    def prepare(self, **changes):
        response = self.client.post(self.edit, self.payload(intent="handoff", **changes))
        quote = self.case.quotes.get()
        url = reverse("appui_devis", args=[self.case.pk, quote.pk])
        self.assertRedirects(response, url, fetch_redirect_response=False)
        page = self.client.get(url)
        form = page.context["form"]
        return (
            quote,
            url,
            {
                "brief": form.initial["brief"],
                "operation": str(form.initial["operation"]),
                "quote_revision": form.initial["quote_revision"],
                "due": (timezone.localdate() + timedelta(days=5)).isoformat(),
            },
        )

    def test_incomplete_is_resumable_and_never_issued_as_zero(self):
        response = self.client.post(
            self.edit, self.payload(intent="draft", units="", pilot="", hours="0")
        )
        quote = self.case.quotes.get()
        self.assertRedirects(response, reverse("devis", args=[self.case.pk, quote.pk]))
        self.assertTrue(quote.incomplete)
        self.assertIsNone(quote.answers["units"])
        self.assertIsNone(quote.answers["pilot"])
        self.assertEqual(quote.answers["hours"], "0")
        self.assertIsNone(quote.snapshot["price"])
        detail = self.client.get(response.url)
        self.assertContains(detail, "Équipements à déployer · à confirmer")
        self.assertContains(detail, "À établir")
        self.assertNotContains(detail, "Enregistrer la remise")
        self.assertContains(self.client.get(reverse("accueil")), "Compléter le questionnaire")
        draft_form = self.client.get(self.edit).context["form"]
        self.assertIsNone(draft_form["units"].value())
        self.assertEqual(draft_form["sites"].value(), 2)
        self.assertEqual(
            self.client.post(
                reverse("remettre", args=[self.case.pk, quote.pk]), {"revision": 1}
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.get(reverse("pdf", args=[self.case.pk, quote.pk])).status_code, 404
        )
        self.assertEqual(Support.objects.count(), 0)
        self.client.post(self.edit, self.payload(revision=1, draft_id=quote.pk))
        quote.refresh_from_db()
        self.assertFalse(quote.incomplete)
        self.assertEqual(quote.snapshot["price"], "1000.00")
        self.assertEqual(quote.snapshot["basis"], "450.00")
        self.assertEqual(quote.snapshot["fee_total"], "50.00")
        self.assertEqual(self.case.quotes.count(), 1)

    def test_handoff_preserves_submitted_answers_after_study_and_replay(self):
        quote, url, submission = self.prepare(units="", schedule="special", acceptance="unknown")
        self.assertFalse(Support.objects.exists())
        self.assertContains(
            self.client.get(url), "La responsabilité de la recette reste à confirmer."
        )
        self.assertRedirects(self.client.get(reverse("appui", args=[self.case.pk])), url)
        self.assertEqual(self.client.post(url, submission).status_code, 302)
        entry = self.case.requests.get()
        snapshot = entry.handoff.copy()
        self.assertEqual(entry.source_quote, quote)
        self.assertEqual(snapshot["revision"], 1)
        self.assertTrue(any("horaires" in p for p in snapshot["warnings"]))
        self.assertNotIn("components", snapshot)
        self.assertNotIn("fees", snapshot)
        self.assertNotIn("margin", snapshot)
        self.assertEqual(self.client.post(url, submission).status_code, 302)
        self.assertEqual(
            self.client.post(url, {**submission, "brief": "Autre besoin"}).status_code, 409
        )
        self.assertEqual(
            self.client.post(url, {**submission, "operation": uuid.uuid4()}).status_code, 409
        )

        self.client.force_login(self.users["manager"])
        transition = reverse("transition", args=[self.case.pk])
        self.client.post(
            transition,
            {
                "revision": 1,
                "request_id": entry.pk,
                "action": "assign",
                "person": self.users["engineer"].pk,
            },
        )
        self.client.force_login(self.users["engineer"])
        case_page = self.client.get(reverse("affaire", args=[self.case.pk]))
        self.assertContains(case_page, "Questionnaire transmis")
        self.assertContains(case_page, "Équipements à déployer · à confirmer")
        self.client.post(transition, {"revision": 2, "request_id": entry.pk, "action": "start"})
        self.client.post(self.edit, self.payload(revision=1, draft_id=quote.pk))
        self.client.post(
            transition,
            {
                "revision": 3,
                "request_id": entry.pk,
                "action": "deliver",
                "note": "Quantités confirmées",
            },
        )
        entry.refresh_from_db()
        self.assertEqual(entry.state, Support.State.DONE)
        self.assertEqual(entry.handoff, snapshot)
        self.client.force_login(self.users["sales"])
        self.assertEqual(self.client.post(url, submission).status_code, 302)
        self.assertEqual(self.case.requests.count(), 1)
        self.assertEqual(Event.objects.filter(label="Demande d’appui soumise").count(), 1)
        self.assertContains(self.client.get(reverse("affaire", args=[self.case.pk])), "Appui livré")
        quote.refresh_from_db()
        self.assertEqual(quote.snapshot["price"], "1000.00")

    def test_revision_and_scope_are_checked_on_confirmation(self):
        quote, url, submission = self.prepare()
        self.assertContains(self.client.get(url), "1 000,00")
        self.client.post(self.edit, self.payload(revision=1, draft_id=quote.pk, units=20))
        self.assertEqual(self.client.post(url, submission).status_code, 409)
        self.assertFalse(self.case.requests.exists())
        self.assertEqual(
            self.client.post(
                self.edit, self.payload(intent="handoff", revision=1, draft_id=quote.pk)
            ).status_code,
            409,
        )
        other = Case.objects.create(
            client="Autre", title="Autre dossier", owner=self.users["sales"], team=self.case.team
        )
        wrong = reverse("appui_devis", args=[other.pk, quote.pk])
        self.assertEqual(self.client.get(wrong).status_code, 404)
        self.assertEqual(self.client.post(wrong, submission).status_code, 404)
        for role in ["manager", "director"]:
            self.client.force_login(self.users[role])
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(
                self.client.post(self.edit, self.payload(intent="handoff")).status_code, 403
            )
        outsider = User.objects.create_user(
            "hors-equipe", role="manager", team=Team.objects.create(name="Autre équipe")
        )
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(Support.objects.exists())

    def test_open_request_keeps_its_context_when_a_second_tab_prepares_a_handoff(self):
        quote, url, submission = self.prepare(units="")
        self.client.post(url, submission)
        newer = self.client.post(
            self.edit, self.payload(intent="handoff", draft_id=quote.pk, revision=1)
        )
        self.assertRedirects(newer, reverse("affaire", args=[self.case.pk]))
        quote.refresh_from_db()
        self.assertEqual(quote.snapshot["price"], "1000.00")
        self.assertEqual(self.case.requests.count(), 1)
        self.assertIsNone(self.case.requests.get().handoff["price"])

    def test_partial_accepts_unknowns_but_not_invalid_known_values(self):
        for bad in (
            {"units": -1},
            {"outsourced": 13},
            {"sites": 3, "visits": 1},
            {"service": ""},
            {"pilot": "invalide"},
        ):
            result = self.client.post(self.edit, self.payload(intent="draft", **bad))
            self.assertTrue(result.context["form"].errors)
        strict = self.client.post(self.edit, self.payload(intent="save", units=""))
        self.assertIn("units", strict.context["form"].errors)
        self.assertFalse(Quote.objects.exists())

    def test_unpriced_service_can_be_referred_without_inventing_a_tariff(self):
        Tariff.objects.filter(service=self.service).delete()
        quote, url, submission = self.prepare()
        self.assertTrue(quote.incomplete)
        self.assertContains(self.client.get(url), "Aucun tarif publié")
        self.client.post(url, submission)
        self.assertIsNone(self.case.requests.get().handoff["price"])
        self.assertEqual(
            self.client.post(
                reverse("remettre", args=[self.case.pk, quote.pk]), {"revision": 1}
            ).status_code,
            409,
        )

    def test_portfolio_uses_only_offers_actually_remitted(self):
        self.client.post(self.edit, self.payload())
        first = self.case.quotes.get()
        self.client.post(reverse("remettre", args=[self.case.pk, first.pk]), {"revision": 1})
        original_pdf = bytes(self.case.quotes.get().pdf)
        self.client.post(self.edit, self.payload(intent="draft", units=""))
        page = self.client.get(reverse("accueil"))
        self.assertContains(page, "1 000,00")
        self.assertIsNone(page.context["rows"][0].last_price)
        self.assertEqual(bytes(Quote.objects.get(pk=first.pk).pdf), original_pdf)


@skipUnless(connection.vendor == "postgresql", "Vérification du verrou PostgreSQL")
class SimultaneousHandoffTest(TransactionTestCase):
    def test_concurrent_confirmation_creates_one_support(self):
        users, case = sample_data()
        service = Service.objects.get(code="DEP-POSTE")
        day = timezone.localdate()
        quote = Quote.objects.create(
            case=case,
            number=1,
            service=service,
            valuation=day,
            answers=answers(),
            snapshot=price(service, day, answers()),
        )
        url = reverse("appui_devis", args=[case.pk, quote.pk])
        data = {"brief": "Vérifier le pilote", "operation": str(uuid.uuid4()), "quote_revision": 1}
        barrier = Barrier(2)
        statuses, errors = [], []

        def confirm():
            try:
                close_old_connections()
                client = Client()
                client.force_login(User.objects.get(pk=users["sales"].pk))
                barrier.wait(timeout=10)
                statuses.append(client.post(url, data).status_code)
            except Exception as exc:
                errors.append(str(exc))
            finally:
                connections.close_all()

        threads = [Thread(target=confirm) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        self.assertFalse(errors)
        self.assertEqual(statuses, [302, 302])
        self.assertEqual(case.requests.count(), 1)
        self.assertEqual(Event.objects.filter(label="Demande d’appui soumise").count(), 1)
