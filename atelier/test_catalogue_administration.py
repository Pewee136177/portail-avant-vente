from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Service, Tariff
from .services import price
from .tests import answers, sample_data


class CatalogEditorialTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users, _ = sample_data()
        cls.service = Service.objects.get(code="DEP-POSTE")

    def test_editor_can_publish_commercial_guidance_independently_of_prices(self):
        day = timezone.localdate()
        original = price(self.service, day, answers())
        payload = {
            "name": self.service.name,
            "description": self.service.description,
            "active": True,
            "search_terms": "déménagement informatique",
            "customer_questions": "Quelle est la date de déménagement ?\nQuels locaux restent ouverts ?",
        }
        edit = reverse("ref_edit", args=["prestation", self.service.pk])
        self.client.force_login(self.users["sales"])
        self.assertEqual(self.client.post(edit, payload).status_code, 403)
        self.client.force_login(self.users["admin"])
        self.assertRedirects(self.client.post(edit, payload), reverse("admin_catalogue"))
        self.service.refresh_from_db()
        self.assertEqual(self.service.customer_questions, payload["customer_questions"])
        self.assertEqual(price(self.service, day, answers()), original)
        self.assertEqual(Tariff.objects.filter(service=self.service).count(), 1)
        self.client.force_login(self.users["sales"])
        results = self.client.get(reverse("catalogue"), {"q": "déménagement"})
        self.assertContains(results, self.service.name)
        self.assertContains(results, "Quels locaux restent ouverts ?")

    def test_guidance_is_optional_for_a_new_service(self):
        self.client.force_login(self.users["admin"])
        response = self.client.post(
            reverse("ref_create", args=["prestation"]),
            {
                "code": "NOUVELLE",
                "name": "Intervention pilote",
                "description": "Intervention sur site.",
                "active": True,
            },
        )
        self.assertRedirects(response, reverse("admin_catalogue"))
        item = Service.objects.get(code="NOUVELLE")
        self.assertEqual((item.search_terms, item.customer_questions), ("", ""))
