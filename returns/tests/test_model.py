import tempfile
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from returns.importer import import_history
from returns.ml import FEATURES, training_data
from returns.models import HistoricalOrder, ModelVersion, PredictionLog

ORDER = {
    "email": "new@example.com",
    "sku": "lamp",
    "extraCode": None,
    "channel": "app",
    "createdAt": "2026-07-01T22:15:00Z",
}


def train(min_auc):
    call_command("train_return_model", min_auc=min_auc, stdout=StringIO())


class ModelTests(TestCase):
    client_class = APIClient

    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as tmp:
            import_history(settings.BASE_DIR / "order_history.csv", Path(tmp, "rejects.csv"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MODEL_DIR=tmp.name)
        override.enable()
        self.addCleanup(override.disable)

    def predict(self, status=200, **changes):
        response = self.client.post(
            "/api/predictions/return-risk", {**ORDER, **changes}, format="json"
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def active(self):
        return self.client.get("/api/models/active")

    def test_failed_gate_keeps_the_previous_version_serving(self):
        train(0)
        first = ModelVersion.objects.get()
        with self.assertRaisesMessage(CommandError, "not activated"):
            train(0.99)
        rejected = ModelVersion.objects.exclude(pk=first.pk).get()
        self.assertFalse(rejected.is_active)
        self.assertTrue(Path(settings.MODEL_DIR, rejected.artifact_path).is_file())
        self.assertIn(rejected.version, rejected.artifact_path)
        self.assertEqual(self.active().json()["version"], first.version)
        self.assertEqual(self.predict()["modelVersion"], first.version)

    def test_new_active_version_is_used_without_a_restart(self):
        train(0)
        first = self.predict()["modelVersion"]
        train(0)
        second = self.predict()["modelVersion"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.active().json()["version"], second)
        self.assertEqual(ModelVersion.objects.filter(is_active=True).count(), 1)

    def test_database_refuses_two_active_versions(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            for version in "ab":
                ModelVersion.objects.create(version=version, metrics={}, is_active=True)

    def test_prediction_writes_one_log_row(self):
        train(0)
        # The instant of ada's last order, which is therefore not a prior one.
        body = self.predict(
            email=" ADA@example.com",
            sku="stool",
            extraCode="cushion",
            createdAt="2026-06-23T00:50:00+02:00",
        )
        self.assertTrue(0 <= body["probability"] <= 1)
        log = PredictionLog.objects.get()
        self.assertTrue(log.model_version.is_active)
        self.assertEqual(
            body, {"probability": log.probability, "modelVersion": log.model_version.version}
        )
        # hour is in UTC; the earlier orders are H0003, H0046 and H0102.
        self.assertEqual([log.features[name] for name in FEATURES], [1, 1, 1, 0, 22, 3])

    def test_errors(self):
        self.assertEqual(self.active().status_code, 404)
        self.assertEqual(self.active().json(), {"error": "no_active_model"})
        self.assertEqual(self.predict(503), {"error": "model_not_trained"})
        self.assertEqual(self.predict(400, sku="desk"), {"error": "unknown_item"})
        self.assertEqual(self.predict(400, extraCode="cushion"), {"error": "extra_not_allowed"})
        self.assertEqual(self.predict(400, createdAt="2026-07-01"), {"error": "bad_date"})
        self.assertEqual(self.predict(400, email=None), {"error": "invalid_request"})
        self.assertFalse(PredictionLog.objects.exists())

    def test_metrics(self):
        train(0)
        metrics = self.active().json()["metrics"]
        self.assertEqual((metrics["rows"], metrics["trainRows"]), (112, 89))
        self.assertEqual(metrics["features"], FEATURES)
        # Fixed by random_state=0 and the row order: 75 of 112 pairs ranked correctly.
        self.assertAlmostEqual(metrics["holdoutAuc"], 75 / 112)
        for name in ("holdoutAccuracy", "baselineAccuracy", "holdoutAuc"):
            self.assertTrue(0 <= metrics[name] <= 1)

    def test_training_and_serving_count_prior_orders_the_same_way(self):
        # Two orders at one instant are not earlier than each other.
        twin = HistoricalOrder.objects.filter(email="ada@example.com").latest("created_at")
        twin.pk, twin.order_id = None, "H9999"
        twin.save()
        X, _ = training_data()
        orders = HistoricalOrder.objects.order_by("order_id")
        expected = [
            HistoricalOrder.objects.filter(email=o.email, created_at__lt=o.created_at).count()
            for o in orders
        ]
        self.assertEqual([row[FEATURES.index("prior_orders")] for row in X], expected)

    def test_rollback_command(self):
        train(0)
        train(0)
        old, new = ModelVersion.objects.order_by("id")
        call_command("activate_model", old.version, stdout=StringIO())
        self.assertEqual(self.predict()["modelVersion"], old.version)
        # A version that cannot be loaded, or does not exist, must not take over.
        Path(settings.MODEL_DIR, new.artifact_path).write_bytes(b"corrupt")
        with self.assertLogs("returns.ml", "ERROR"), self.assertRaises(CommandError):
            call_command("activate_model", new.version)
        with self.assertRaisesMessage(CommandError, "not_found"):
            call_command("activate_model", "nope")
        self.assertEqual(self.predict()["modelVersion"], old.version)

    def test_missing_artifact_answers_503(self):
        train(0)
        ModelVersion.objects.update(artifact_path="gone")
        with self.assertLogs("returns.ml", "ERROR"):
            self.assertEqual(self.predict(503), {"error": "model_unavailable"})

    def test_too_few_returns_to_measure_auc(self):
        keep = HistoricalOrder.objects.filter(returned=True).values("pk")[:2]
        HistoricalOrder.objects.exclude(pk__in=list(keep.values_list("pk", flat=True))).update(
            returned=False
        )
        with self.assertRaisesMessage(CommandError, "not_enough_data"):
            train(0)


class TrainWithoutHistoryTests(TestCase):
    def test_fails_cleanly(self):
        with self.assertRaisesMessage(CommandError, "not_enough_data"):
            train(0)
        self.assertFalse(ModelVersion.objects.exists())
