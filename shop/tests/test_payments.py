import json
from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import OperationalError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from config.errors import DomainError
from shop import services
from shop.models import Cart, CartLine, Order, OrderLine, PaymentAttempt, Product

NOON = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
LAMP = {"sku": "lamp", "name": "Maple lamp", "unitPriceCents": 8000, "qty": 1}


class ApiTestCase(TestCase):
    client_class = APIClient

    def post(self, path, body=None, status=200):
        response = self.client.post(path, body, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def put_line(self, cart_id, sku, qty, status=200):
        response = self.client.put(
            f"/api/carts/{cart_id}/lines/", {"sku": sku, "qty": qty}, format="json"
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def cart_with(self, **lines):
        cart_id = self.post("/api/carts/", status=201)["id"]
        for sku, qty in lines.items():
            self.put_line(cart_id, sku, qty)
        return cart_id

    def begin(self, cart_id, status=200):
        return self.post("/api/payments/begin/", {"cartId": cart_id}, status)

    def stock(self, sku):
        return self.client.get(f"/api/catalog/{sku}").json()["stock"]


class PaymentTests(ApiTestCase):
    def test_complete_uses_snapshot_not_live_cart(self):
        cart_id = self.cart_with(lamp=1)
        with patch("django.utils.timezone.now", return_value=NOON):
            attempt = self.begin(cart_id)
        self.assertEqual(
            attempt,
            {
                "id": attempt["id"],
                "status": "pending",
                "amountCents": 8000,
                "holdExpiresAt": "2026-06-01T12:15:00+00:00",
                "lines": [LAMP],
            },
        )
        self.assertEqual(self.stock("lamp"), 4)

        self.put_line(cart_id, "lamp", 3)
        self.put_line(cart_id, "bulb", 1)
        self.assertEqual(self.begin(cart_id), attempt)
        self.assertEqual(self.stock("lamp"), 4)

        # Neither a catalogue change nor a posted body may leak into the order.
        Product.objects.filter(sku="lamp").update(unit_price_cents=1, name="Renamed")
        order = self.post(
            f"/api/payments/{attempt['id']}/complete/", {"lines": [{"sku": "bulb", "qty": 5}]}
        )
        self.assertEqual(
            order,
            {
                "id": order["id"],
                "attemptId": attempt["id"],
                "amountCents": 8000,
                "lines": [LAMP],
            },
        )
        self.assertEqual((self.stock("lamp"), self.stock("bulb")), (4, 5))

    def test_completing_again_replays_the_same_order(self):
        attempt = self.begin(self.cart_with(lamp=1))
        url = f"/api/payments/{attempt['id']}/complete/"
        self.assertEqual(self.post(url), self.post(url))
        self.assertEqual((Order.objects.count(), OrderLine.objects.count()), (1, 1))
        self.assertEqual(self.stock("lamp"), 4)

    def test_expiry_restores_stock_and_blocks_completion(self):
        completed = self.begin(self.cart_with(bulb=1))
        self.post(f"/api/payments/{completed['id']}/complete/")
        with patch("django.utils.timezone.now", return_value=NOON):
            attempt = self.begin(self.cart_with(lamp=1))
        self.assertEqual(self.stock("lamp"), 4)

        early = {"now": "2026-06-01T12:14:59+00:00"}
        self.assertEqual(self.post("/api/payments/expire/", early), {"expired": 0})
        due = {"now": attempt["holdExpiresAt"]}
        self.assertEqual(self.post("/api/payments/expire/", due), {"expired": 1})
        self.assertEqual(self.post("/api/payments/expire/", due), {"expired": 0})
        self.assertEqual((self.stock("lamp"), self.stock("bulb")), (5, 4))
        self.assertEqual(
            self.post(f"/api/payments/{attempt['id']}/complete/", status=409),
            {"error": "hold_expired"},
        )
        self.assertFalse(Order.objects.filter(attempt=attempt["id"]).exists())

    def test_insufficient_stock_writes_nothing(self):
        cart_id = self.cart_with(bulb=1, lamp=6)
        self.assertEqual(self.begin(cart_id, 409), {"error": "insufficient_stock"})
        self.assertFalse(PaymentAttempt.objects.exists())
        self.assertEqual((self.stock("lamp"), self.stock("bulb")), (5, 5))

    def test_second_begin_while_pending_takes_no_second_hold(self):
        # Takes all the stock, so rechecking stock on the second call would fail.
        cart_id = self.cart_with(lamp=5)
        first = self.begin(cart_id)
        self.assertEqual(self.begin(cart_id), first)
        self.put_line(cart_id, "lamp", 0)
        self.assertEqual(self.begin(cart_id), first)
        self.assertEqual(self.stock("lamp"), 0)
        self.assertEqual(PaymentAttempt.objects.count(), 1)

    def test_empty_and_invalid_carts(self):
        self.assertEqual(self.begin(self.cart_with(), 400), {"error": "empty_cart"})
        self.assertEqual(
            self.begin(self.cart_with(lamp=1, ghost=1), 400), {"error": "invalid_cart"}
        )
        cart = Cart.objects.create()
        CartLine.objects.create(cart=cart, sku="lamp", qty=0)
        with self.assertRaisesMessage(DomainError, "invalid_cart"):
            services.begin_payment(cart.id)
        self.assertEqual(self.stock("lamp"), 5)

    def test_cart_lines_upsert_and_remove(self):
        cart_id = self.cart_with(lamp=1, bulb=2)
        updated_at = Cart.objects.get(pk=cart_id).updated_at
        self.assertEqual(
            self.put_line(cart_id, "lamp", 3),
            {"id": cart_id, "lines": [{"sku": "lamp", "qty": 3}, {"sku": "bulb", "qty": 2}]},
        )
        self.assertEqual(self.put_line(cart_id, "lamp", 0)["lines"], [{"sku": "bulb", "qty": 2}])
        self.assertGreater(Cart.objects.get(pk=cart_id).updated_at, updated_at)
        self.assertEqual(self.put_line(cart_id, "lamp", -1, 400), {"error": "invalid_cart"})

    def test_missing_things_and_bad_bodies(self):
        missing = "00000000-0000-0000-0000-000000000000"
        for bad_id in (missing, "nope"):
            self.assertEqual(self.begin(bad_id, 404), {"error": "not_found"})
            self.put_line(bad_id, "lamp", 1, 404)
            self.post(f"/api/payments/{bad_id}/complete/", status=404)
        self.assertEqual(self.client.get("/api/catalog/nope").json(), {"error": "not_found"})
        for body in (
            {},
            {"now": "2026-06-01"},
            {"now": "2026-06-01T12:00:00"},
            {"now": "0001-01-01T00:00:00+14:00"},
        ):
            self.assertEqual(
                self.post("/api/payments/expire/", body, 400), {"error": "invalid_request"}
            )
        self.assertEqual(self.client.get("/api/catalog/%00").status_code, 404)

    def test_expiry_works_through_every_batch(self):
        for _ in range(5):
            self.begin(self.cart_with(lamp=1))
        with patch("shop.services.EXPIRE_BATCH", 2):
            self.assertEqual(services.expire_holds(timezone.now() + timedelta(hours=1)), 5)
        self.assertEqual(self.stock("lamp"), 5)

    def test_unreadable_json_is_a_client_error(self):
        for body in ("{", "[" * 50_000):
            response = self.client.post(
                "/api/payments/begin/", body, content_type="application/json"
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json(), {"error": "invalid_request"})

    def test_expire_holds_command_sweeps_due_holds_only(self):
        old, new = self.begin(self.cart_with(lamp=2)), self.begin(self.cart_with(lamp=1))
        PaymentAttempt.objects.filter(pk=old["id"]).update(
            hold_expires_at=timezone.now() - timedelta(seconds=1)
        )
        out = StringIO()
        call_command("expire_holds", stdout=out)
        self.assertEqual(out.getvalue().strip(), "expired 1")
        self.assertEqual(PaymentAttempt.objects.get(pk=new["id"]).status, "pending")
        self.assertEqual(self.stock("lamp"), 4)


class OperationsTests(ApiTestCase):
    def test_health(self):
        # Probes come by IP address, which is not in ALLOWED_HOSTS.
        for path in ("/healthz", "/livez"):
            response = self.client.get(path, HTTP_HOST="10.0.0.7")
            self.assertEqual((response.status_code, response.json()), (200, {"status": "ok"}))
        with patch("config.health.connection.cursor", side_effect=OperationalError):
            self.assertEqual(self.client.get("/healthz").status_code, 503)
            self.assertEqual(self.client.get("/livez").status_code, 200)

    def test_oversized_body_is_refused(self):
        self.assertEqual(self.begin("x" * 70_000, 413), {"error": "payload_too_large"})

    def test_every_endpoint_is_documented(self):
        out = StringIO()
        call_command(
            "spectacular", validate=True, fail_on_warn=True, format="openapi-json", stdout=out
        )
        self.assertEqual(
            set(json.loads(out.getvalue())["paths"]),
            {
                "/api/carts/",
                "/api/carts/{cart_id}/lines/",
                "/api/catalog/{sku}",
                "/api/payments/begin/",
                "/api/payments/{attempt_id}/complete/",
                "/api/payments/expire/",
                "/api/models/active",
                "/api/predictions/return-risk",
            },
        )

    def test_swagger_is_not_served_in_production(self):  # tests run with DEBUG off
        self.assertEqual(self.client.get("/api/docs/").status_code, 404)

    def test_failures_are_json(self):
        self.assertEqual(self.client.get("/api/none").json(), {"error": "not_found"})
        self.client.raise_request_exception = False
        for error, status, code in (
            (OperationalError("lock timeout"), 503, "unavailable"),
            (RuntimeError("bug"), 500, "internal_error"),
        ):
            with (
                patch("shop.services.create_cart", side_effect=error),
                self.assertLogs(level="ERROR"),
            ):
                self.assertEqual(self.post("/api/carts/", status=status), {"error": code})
