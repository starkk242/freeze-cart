"""Real overlap on real row locks: threads with their own database connections."""

import time
from concurrent.futures import ThreadPoolExecutor

from django.db import connection, transaction
from django.test import TransactionTestCase

from config.errors import DomainError
from shop import services
from shop.models import Cart, CartLine, Order, OrderLine, PaymentAttempt, Product


def run_overlapping(locked_row, *calls):
    """Hold locked_row until every call is blocked in Postgres, then let them race.

    A bare thread start could finish one call before the other begins and prove
    nothing; here all of them are inside their transaction at the same time.
    """

    def run(call):
        try:
            return call()
        except DomainError as exc:
            return exc.code
        finally:
            connection.close()

    with ThreadPoolExecutor(len(calls)) as pool:
        with transaction.atomic():
            locked_row.get()
            futures = [pool.submit(run, call) for call in calls]
            deadline = time.monotonic() + 10
            waiting = 0
            while waiting < len(calls):
                if time.monotonic() > deadline:
                    raise AssertionError(f"only {waiting} of {len(calls)} calls blocked")
                time.sleep(0.01)
                with connection.cursor() as cursor:
                    # Postgres caches this view for the length of a transaction.
                    cursor.execute("SELECT pg_stat_clear_snapshot()")
                    cursor.execute(
                        "SELECT count(*) FROM pg_stat_activity"
                        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                    )
                    waiting = cursor.fetchone()[0]
        return [future.result(timeout=10) for future in futures]


class ConcurrencyTests(TransactionTestCase):
    serialized_rollback = True  # keep the catalogue seeded by the migration

    def setUp(self):
        self.cart = Cart.objects.create()
        CartLine.objects.create(cart=self.cart, sku="lamp", qty=1)

    def stock(self):
        return Product.objects.get(sku="lamp").stock

    def test_overlapping_completions_write_one_order(self):
        attempt = services.begin_payment(self.cart.id)
        first, second = run_overlapping(
            PaymentAttempt.objects.select_for_update().filter(pk=attempt.pk),
            lambda: services.complete_payment(attempt.pk),
            lambda: services.complete_payment(attempt.pk),
        )
        self.assertEqual(first, second)
        self.assertEqual(Order.objects.get(), first)
        self.assertEqual(OrderLine.objects.count(), 1)
        self.assertEqual(self.stock(), 4)

    def test_completion_racing_expiry_has_one_winner(self):
        attempt = services.begin_payment(self.cart.id)
        completed, expired = run_overlapping(
            PaymentAttempt.objects.select_for_update().filter(pk=attempt.pk),
            lambda: services.complete_payment(attempt.pk),
            lambda: services.expire_holds(attempt.hold_expires_at),
        )
        if expired:
            self.assertEqual(
                (completed, Order.objects.count(), self.stock()), ("hold_expired", 0, 5)
            )
        else:
            self.assertEqual((completed, self.stock()), (Order.objects.get(), 4))

    def test_overlapping_begins_take_one_hold(self):
        first, second = run_overlapping(
            Cart.objects.select_for_update().filter(pk=self.cart.pk),
            lambda: services.begin_payment(self.cart.pk),
            lambda: services.begin_payment(self.cart.pk),
        )
        self.assertEqual(first, second)
        self.assertEqual(self.stock(), 4)

    def test_two_carts_cannot_both_take_the_last_lamp(self):
        Product.objects.filter(sku="lamp").update(stock=1)
        other = Cart.objects.create()
        CartLine.objects.create(cart=other, sku="lamp", qty=1)
        results = run_overlapping(
            Product.objects.select_for_update().filter(sku="lamp"),
            lambda: services.begin_payment(self.cart.pk),
            lambda: services.begin_payment(other.pk),
        )
        self.assertEqual(results.count("insufficient_stock"), 1)
        self.assertEqual((PaymentAttempt.objects.count(), self.stock()), (1, 0))
