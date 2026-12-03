from datetime import timedelta
from threading import Barrier, Thread
from unittest import skipUnless
from uuid import uuid4

from django.db import close_old_connections, connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Activity, Case, Event, Quote, Service, Support, Team, User
from .services import price
from .tests import answers, sample_data


class WorkloadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users, cls.case = sample_data()
        cls.pilot = cls.users["engineer"]
        cls.second = User.objects.create_user("autre_av", role="engineer", team=cls.case.team)
        cls.support = Support.objects.create(
            case=cls.case,
            brief="Étude du déploiement",
            assignee=cls.pilot,
            state=Support.State.STUDY,
        )

    def setUp(self):
        self.board_url = reverse("pilotage")
        self.edit_url = reverse("reste_a_faire", args=[self.case.pk, self.support.pk])
        self.client.force_login(self.users["manager"])

    def activity(self, person, minutes, day, case=None):
        return Activity.objects.create(
            case=case or self.case, person=person, minutes=minutes, day=day, kind="etude"
        )

    def test_realised_hours_use_work_date_and_current_estimate_counts_open_dossiers_only(self):
        today = timezone.localdate()
        start = today - timedelta(days=10)
        end = today - timedelta(days=3)
        closed = Case.objects.create(
            title="Clôturé",
            client="Ancien client",
            owner=self.users["sales"],
            team=self.case.team,
            outcome=Case.Outcome.WON,
        )
        Support.objects.create(
            case=closed,
            brief="Étude livrée",
            assignee=self.pilot,
            state=Support.State.DONE,
            remaining_minutes=90,
        )
        Support.objects.create(
            case=self.case,
            brief="Premier appui livré",
            assignee=self.pilot,
            state=Support.State.DONE,
            remaining_minutes=270,
        )
        self.activity(self.pilot, 120, start)
        self.activity(self.second, 90, end)
        self.activity(self.pilot, 15, end, closed)
        self.activity(self.pilot, 18, start - timedelta(days=1))
        self.activity(self.pilot, 25, end + timedelta(days=1))

        other_team = Team.objects.create(name="Équipe étrangère")
        outsider = User.objects.create_user("autre_pilote", role="engineer", team=other_team)
        owner = User.objects.create_user("autre_commercial", role="sales", team=other_team)
        private = Case.objects.create(
            client="Client confidentiel", title="Périmètre étranger", team=other_team, owner=owner
        )
        self.activity(outsider, 360, start, private)
        Support.objects.create(
            case=private,
            brief="Étude privée",
            assignee=outsider,
            state=Support.State.STUDY,
            remaining_minutes=455,
        )

        self.client.post(self.edit_url, {"revision": self.support.revision, "minutes": 180})
        response = self.client.get(self.board_url, {"du": start.isoformat(), "au": end.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_done"], 225)
        self.assertEqual(response.context["total_remaining"], 180)
        self.assertEqual(response.context["missing"], 0)
        self.assertNotContains(response, "Client confidentiel")
        self.assertNotContains(response, outsider.username)

    def test_reassignment_moves_remaining_work_and_preserves_each_contributors_actuals(self):
        day = timezone.localdate()
        self.activity(self.pilot, 120, day)
        self.activity(self.second, 90, day)
        self.client.post(self.edit_url, {"revision": 1, "minutes": 180})
        reassigned = self.client.post(
            reverse("transition", args=[self.case.pk]),
            {
                "request_id": self.support.pk,
                "revision": 2,
                "action": "assign",
                "person": self.second.pk,
            },
        )
        self.assertEqual(reassigned.status_code, 302)
        board = self.client.get(self.board_url, {"du": day.isoformat(), "au": day.isoformat()})
        by_person = {row["id"]: row for row in board.context["people"]}
        self.assertEqual(
            (by_person[self.pilot.pk]["done"], by_person[self.pilot.pk]["remaining"]), (120, 0)
        )
        self.assertEqual(
            (by_person[self.second.pk]["done"], by_person[self.second.pk]["remaining"]), (90, 180)
        )
        dossiers = {case.pk: case for case in board.context["rows"]}
        self.assertEqual(dossiers[self.case.pk].done, 210)
        self.assertEqual(dossiers[self.case.pk].current_support[0].assignee_id, self.second.pk)
        self.client.force_login(self.pilot)
        self.assertIn(
            self.client.post(self.edit_url, {"revision": 3, "minutes": 42}).status_code, (403, 404)
        )
        self.support.refresh_from_db()
        self.assertEqual(self.support.remaining_minutes, 180)

    def test_unknown_zero_and_actuals_stay_independent_of_sold_hours(self):
        today = timezone.localdate()
        original_answers = answers(hours="24")
        service = Service.objects.get(code="DEP-POSTE")
        snapshot = price(service, today, original_answers)
        offer = Quote.objects.create(
            case=self.case,
            service=service,
            number=1,
            valuation=today,
            answers=original_answers,
            snapshot=snapshot,
        )
        page = self.client.get(self.board_url)
        self.assertEqual(page.context["missing"], 1)
        self.assertEqual(page.context["total_remaining"], 0)

        self.client.force_login(self.pilot)
        self.assertEqual(self.client.get(self.edit_url).status_code, 200)
        before = timezone.now()
        response = self.client.post(self.edit_url, {"revision": 1, "minutes": 0})
        self.assertEqual(response.status_code, 302)
        self.support.refresh_from_db()
        self.assertEqual(self.support.remaining_minutes, 0)
        self.assertEqual(self.support.estimated_by, self.pilot)
        self.assertGreaterEqual(self.support.estimated_at, before)
        self.assertEqual(self.support.revision, 2)
        self.assertTrue(Event.objects.filter(case=self.case, actor=self.pilot).exists())
        self.assertFalse(Activity.objects.exists())
        offer.refresh_from_db()
        self.assertEqual(offer.snapshot, snapshot)
        self.assertEqual(offer.answers, original_answers)

        self.client.post(
            reverse("activite", args=[self.case.pk]),
            {"day": today.isoformat(), "minutes": 45, "kind": "etude", "operation": str(uuid4())},
        )
        self.client.force_login(self.users["manager"])
        board = self.client.get(self.board_url)
        self.assertEqual(board.context["total_done"], 45)
        self.assertEqual(board.context["total_remaining"], 0)
        self.assertEqual(board.context["missing"], 0)

        reset = self.client.post(self.edit_url, {"revision": 2, "minutes": ""})
        self.assertEqual(reset.status_code, 302)
        self.support.refresh_from_db()
        self.assertIsNone(self.support.remaining_minutes)
        self.assertEqual(self.support.estimated_by, self.users["manager"])
        self.assertEqual(self.support.revision, 3)
        board = self.client.get(self.board_url)
        self.assertEqual(board.context["missing"], 1)
        self.assertEqual(board.context["total_done"], 45)
        self.assertEqual(self.case.events.filter(internal_activity=True).count(), 2)

    def test_estimate_rejects_stale_revision_closed_dossier_and_delivered_request(self):
        invalid = self.client.post(self.edit_url, {"revision": 1, "minutes": -15})
        self.assertIn(invalid.status_code, (200, 400, 422))
        self.support.refresh_from_db()
        self.assertIsNone(self.support.remaining_minutes)
        self.assertEqual(self.support.revision, 1)
        first = self.client.post(self.edit_url, {"revision": 1, "minutes": 150})
        self.assertEqual(first.status_code, 302)
        self.assertEqual(
            self.client.post(self.edit_url, {"revision": 1, "minutes": 7}).status_code, 409
        )
        self.support.refresh_from_db()
        self.assertEqual(self.support.remaining_minutes, 150)
        self.assertEqual(self.support.estimated_by, self.users["manager"])
        self.assertEqual(self.support.revision, 2)
        self.support.state = Support.State.DONE
        self.support.save(update_fields=["state"])
        self.assertIn(
            self.client.post(self.edit_url, {"revision": 2, "minutes": 5}).status_code,
            (403, 404, 409),
        )
        self.support.state = Support.State.STUDY
        self.support.save(update_fields=["state"])
        self.case.outcome = Case.Outcome.LOST
        self.case.save(update_fields=["outcome"])
        self.assertIn(
            self.client.post(self.edit_url, {"revision": 2, "minutes": 10}).status_code,
            (403, 404, 409),
        )
        self.support.refresh_from_db()
        self.assertEqual(self.support.remaining_minutes, 150)
        self.assertEqual(self.support.revision, 2)

    def test_internal_estimate_and_its_history_follow_case_permissions(self):
        manager = self.users["manager"]
        public = Event.objects.create(
            actor=manager, case=self.case, label="Dossier ouvert pour étude"
        )
        self.client.post(self.edit_url, {"revision": 1, "minutes": 127})
        estimate = Event.objects.get(case=self.case, internal_activity=True)
        self.assertEqual(estimate.actor, manager)
        url = reverse("affaire", args=[self.case.pk])
        for user in (manager, self.pilot):
            with self.subTest(user=user):
                self.client.force_login(user)
                detail = self.client.get(url)
                self.assertContains(detail, "Reste à faire AV")
                self.assertContains(detail, "2 h 07")
                self.assertContains(detail, manager.label)
                self.assertContains(detail, estimate.label)
                self.assertIn(estimate, detail.context["events"])
        for user in (self.users["sales"], self.users["director"]):
            with self.subTest(user=user):
                self.client.force_login(user)
                detail = self.client.get(url)
                self.assertContains(detail, public.label)
                self.assertNotContains(detail, "Reste à faire AV")
                self.assertNotContains(detail, "2 h 07")
                self.assertNotContains(detail, estimate.label)
                self.assertNotContains(detail, manager.label)
                self.assertNotIn(estimate, detail.context["events"])

    def test_invalid_period_explains_the_error_and_does_not_display_totals(self):
        for query, invalid_field in (
            ({"du": "2026-03-15", "au": "2026-03-10"}, "au"),
            ({"du": "2026-02-31", "au": "2026-03-10"}, "du"),
            ({"du": "", "au": "2026-03-10"}, "du"),
        ):
            with self.subTest(query=query):
                page = self.client.get(self.board_url, query)
                self.assertEqual(page.status_code, 200)
                self.assertIn(invalid_field, page.context["period"].errors)
                self.assertNotContains(page, "Reste à faire renseigné")
                self.assertNotContains(page, self.case.title)

    def test_manager_board_and_estimate_endpoints_enforce_scope(self):
        peer = Case.objects.create(
            title="Autre dossier",
            client="Autre client",
            owner=self.users["sales"],
            team=self.case.team,
        )
        mismatched = reverse("reste_a_faire", args=[peer.pk, self.support.pk])
        self.assertEqual(
            self.client.post(mismatched, {"revision": 1, "minutes": 15}).status_code, 404
        )
        for role in ("engineer", "admin", "director", "sales"):
            with self.subTest(role=role):
                self.client.force_login(self.users[role])
                self.assertEqual(self.client.get(self.board_url).status_code, 403)
        outsiders = [
            self.second,
            self.users["admin"],
            self.users["director"],
            self.users["sales"],
            User.objects.create_user(
                "autre_manager", role="manager", team=Team.objects.create(name="Hors équipe")
            ),
        ]
        for user in outsiders:
            with self.subTest(username=user.username):
                self.client.force_login(user)
                self.assertIn(self.client.get(self.edit_url).status_code, (403, 404))
                self.assertIn(
                    self.client.post(self.edit_url, {"revision": 1, "minutes": 8}).status_code,
                    (403, 404),
                )
        self.support.refresh_from_db()
        self.assertIsNone(self.support.remaining_minutes)
        self.assertEqual(self.support.revision, 1)


@skipUnless(connection.vendor == "postgresql", "Concurrence des révisions sous PostgreSQL")
class SimultaneousEstimateTest(TransactionTestCase):
    def test_two_estimates_against_same_revision_cannot_both_succeed(self):
        users, case = sample_data()
        request = Support.objects.create(
            case=case,
            brief="Dimensionnement",
            state=Support.State.STUDY,
            assignee=users["engineer"],
        )
        url = reverse("reste_a_faire", args=[case.pk, request.pk])
        barrier = Barrier(2)
        results = []
        faults = []

        def write(user, minutes):
            try:
                close_old_connections()
                client = Client()
                client.force_login(User.objects.get(pk=user.pk))
                barrier.wait(timeout=10)
                status = client.post(url, {"revision": 1, "minutes": minutes}).status_code
                results.append((status, minutes, user.pk))
            except Exception as error:
                faults.append(repr(error))
            finally:
                connections.close_all()

        threads = [
            Thread(target=write, args=(users["engineer"], 120)),
            Thread(target=write, args=(users["manager"], 195)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        self.assertFalse(faults)
        self.assertEqual(sorted(status for status, _, _ in results), [302, 409])
        _, minutes, author_pk = next(result for result in results if result[0] == 302)
        request.refresh_from_db()
        self.assertEqual(
            (request.remaining_minutes, request.estimated_by_id, request.revision),
            (minutes, author_pk, 2),
        )
        self.assertEqual(Event.objects.filter(case=case).count(), 1)
