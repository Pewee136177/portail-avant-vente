import uuid

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from .models import Case, Quote, Service
from .tests import answers, sample_data


class CatalogSelectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users, cls.case = sample_data()
        cls.first = Service.objects.get(code="DEP-POSTE")
        cls.second = Service.objects.create(
            code="CAB-97",
            name="Brassage en baie",
            description="Installation de jarretières cuivre.",
            search_terms="patching, câblage",
            customer_questions="Qui fournit les cordons <CAT6> ?\nCombien de baies ?",
        )
        cls.retired = Service.objects.create(
            code="CAB-10",
            name="Ancien forfait réseau",
            description="Jarretières",
            search_terms="patching",
            active=False,
        )

    def setUp(self):
        self.client.force_login(self.users["sales"])
        self.selection = {"action": "chiffrer", "prestation": self.second.pk}
        self.editor = reverse("chiffrer", args=[self.case.pk])

    def save_first_quote(self):
        response = self.client.post(
            self.editor,
            {
                **answers(units=27),
                "revision": 0,
                "service": self.first.pk,
                "valuation": timezone.localdate().isoformat(),
            },
        )
        self.assertEqual(response.status_code, 302)
        return self.case.quotes.get()

    def test_search_matches_reference_name_or_description_of_active_services(self):
        for phrase in ("cab-9", "brassage", "cuivre", "patching"):
            with self.subTest(phrase=phrase):
                page = self.client.get(reverse("catalogue"), {"q": phrase})
                self.assertContains(page, self.second.name)
                self.assertContains(page, "Qui fournit les cordons &lt;CAT6&gt; ?")
                self.assertNotContains(page, self.first.name)
                self.assertNotContains(page, self.retired.name)
        page = self.client.get(reverse("catalogue"), {"q": "horscatalogue"})
        self.assertNotContains(page, self.second.name)
        self.assertNotContains(page, self.first.name)

    def test_catalog_offer_carries_selection_into_eligible_case_and_new_case(self):
        catalog = self.client.get(reverse("catalogue"), {"q": self.second.code})
        chooser_url = reverse("affaires", query=self.selection)
        self.assertContains(catalog, escape(chooser_url))
        page = self.client.get(chooser_url)
        edit_url = reverse("chiffrer", args=[self.case.pk], query={"prestation": self.second.pk})
        self.assertContains(page, edit_url)
        self.assertInHTML(
            f'<input type="hidden" name="prestation" value="{self.second.pk}">',
            page.content.decode(),
        )
        new_url = reverse("nouvelle_affaire", query=self.selection)
        self.assertContains(page, escape(new_url))
        form = self.client.get(edit_url).context["form"]
        self.assertEqual(form["service"].value(), self.second.pk)
        self.assertEqual(Case.objects.count(), 1)
        self.assertFalse(Quote.objects.exists())

        new_case_id = uuid.uuid4()
        response = self.client.post(
            new_url, {"operation": new_case_id, "client": "Collectif des Halles", "title": "Essai"}
        )
        next_edit = reverse("chiffrer", args=[new_case_id], query={"prestation": self.second.pk})
        self.assertRedirects(response, next_edit)
        self.assertEqual(
            self.client.get(next_edit).context["form"]["service"].value(), self.second.pk
        )
        self.assertFalse(Quote.objects.exists())

    def test_catalog_preserves_existing_draft_and_revision(self):
        draft = self.save_first_quote()
        saved_snapshot = draft.snapshot
        page = self.client.get(self.editor, {"prestation": self.second.pk}, follow=True)
        self.assertContains(page, "Cette affaire a déjà un brouillon")
        form = page.context["form"]
        self.assertEqual(form["service"].value(), self.first.pk)
        self.assertEqual(form["units"].value(), 27)
        self.assertEqual(form["draft_id"].value(), str(draft.pk))
        draft.refresh_from_db()
        self.assertEqual(draft.snapshot, saved_snapshot)
        self.assertEqual(draft.revision, 1)
        self.assertEqual(self.case.quotes.count(), 1)

    def test_different_service_after_issue_uses_fresh_answers(self):
        previous = self.save_first_quote()
        self.client.post(reverse("remettre", args=[self.case.pk, previous.pk]), {"revision": 1})
        previous.refresh_from_db()
        self.assertIsNotNone(previous.issued)
        saved_pdf = bytes(previous.pdf)
        same = self.client.get(self.editor, {"prestation": self.first.pk}).context["form"]
        self.assertEqual(same["units"].value(), 27)
        different = self.client.get(self.editor, {"prestation": self.second.pk}).context["form"]
        self.assertEqual(different["service"].value(), self.second.pk)
        self.assertNotEqual(different["units"].value(), 27)
        self.assertIsNone(different["draft_id"].value())
        self.assertEqual(self.case.quotes.count(), 1)
        self.assertEqual(bytes(Quote.objects.get(pk=previous.pk).pdf), saved_pdf)

    def test_retired_or_malformed_selection_fails_before_creating_a_case(self):
        for value in (self.retired.pk, "incorrect"):
            params = {"action": "chiffrer", "prestation": value}
            for url in (reverse("affaires"), reverse("nouvelle_affaire"), self.editor):
                with self.subTest(url=url, prestation=value):
                    self.assertEqual(self.client.get(url, params).status_code, 404)
            response = self.client.post(
                reverse("nouvelle_affaire", query=params),
                {"operation": uuid.uuid4(), "client": "Client", "title": "Déploiement"},
            )
            self.assertEqual(response.status_code, 404)
        self.assertEqual(Case.objects.count(), 1)
        self.assertFalse(Quote.objects.exists())

    def test_selection_only_applies_to_sales_quotation_path(self):
        alternate = Case.objects.create(
            owner=self.users["manager"],
            team=self.case.team,
            client="Autre client",
            title="Confidentiel",
        )
        chooser = self.client.get(reverse("affaires"), self.selection)
        self.assertNotContains(chooser, alternate.title)
        self.assertEqual(
            self.client.get(
                reverse("chiffrer", args=[alternate.pk]), {"prestation": self.second.pk}
            ).status_code,
            404,
        )
        support = self.client.get(
            reverse("affaires"), {"action": "appui", "prestation": self.retired.pk}
        )
        self.assertContains(support, reverse("appui", args=[self.case.pk]))
        self.client.force_login(self.users["director"])
        listing = self.client.get(reverse("affaires"), self.selection)
        self.assertContains(listing, reverse("affaire", args=[self.case.pk]))
        self.assertNotContains(listing, self.editor)
        self.assertNotContains(self.client.get(reverse("catalogue")), "Chiffrer cette prestation")
