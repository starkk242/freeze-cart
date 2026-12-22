import logging
from collections import Counter
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from config.errors import DomainError

from .models import Cart, CartLine, Order, OrderLine, PaymentAttempt, Product

logger = logging.getLogger(__name__)

HOLD = timedelta(minutes=15)
EXPIRE_BATCH = 500
Status = PaymentAttempt.Status

# Lock order everywhere: cart or attempt first, then products by sku. Keeping
# to it is what prevents deadlocks between begin, complete and expire.


def _get(queryset, pk):
    if "\0" in str(pk):  # Postgres text cannot hold it, so nothing can match
        raise DomainError("not_found")
    try:
        return queryset.get(pk=pk)
    except (queryset.model.DoesNotExist, ValidationError):  # ValidationError: not a UUID
        raise DomainError("not_found") from None


def create_cart():
    return Cart.objects.create()


def get_product(sku):
    return _get(Product.objects, sku)


@transaction.atomic
def set_cart_line(cart_id, sku, qty):
    if qty < 0:
        raise DomainError("invalid_cart")
    # Same lock as begin_payment, so a snapshot never sees a half-made change.
    cart = _get(Cart.objects.select_for_update(), cart_id)
    if qty == 0:
        cart.lines.filter(sku=sku).delete()
    else:
        CartLine.objects.update_or_create(cart=cart, sku=sku, defaults={"qty": qty})
    cart.save(update_fields=["updated_at"])
    return cart


@transaction.atomic
def begin_payment(cart_id):
    cart = _get(Cart.objects.select_for_update(), cart_id)

    # Before any cart check: once a hold exists, later cart edits are irrelevant.
    pending = cart.attempts.filter(status=Status.PENDING).first()
    if pending:
        return pending

    lines = list(cart.lines.all())
    if not lines:
        raise DomainError("empty_cart")
    products = {
        p.sku: p
        for p in Product.objects.select_for_update()
        .filter(sku__in=[line.sku for line in lines])
        .order_by("sku")
    }
    if any(line.qty < 1 or line.sku not in products for line in lines):
        raise DomainError("invalid_cart")
    if any(products[line.sku].stock < line.qty for line in lines):
        raise DomainError("insufficient_stock")

    snapshot = [
        {
            "sku": line.sku,
            "name": products[line.sku].name,
            "unitPriceCents": products[line.sku].unit_price_cents,
            "qty": line.qty,
        }
        for line in lines
    ]
    for line in lines:
        Product.objects.filter(sku=line.sku).update(stock=F("stock") - line.qty)
    return PaymentAttempt.objects.create(
        cart=cart,
        amount_cents=sum(s["unitPriceCents"] * s["qty"] for s in snapshot),
        snapshot=snapshot,
        hold_expires_at=timezone.now() + HOLD,
    )


@transaction.atomic
def complete_payment(attempt_id):
    # The row lock makes overlapping completions (and expire_holds) take turns:
    # whoever is second reads the status the first one committed.
    attempt = _get(PaymentAttempt.objects.select_for_update(), attempt_id)
    if attempt.status == Status.COMPLETED:
        return attempt.order
    if attempt.status == Status.EXPIRED:
        raise DomainError("hold_expired")

    order = Order.objects.create(attempt=attempt)
    OrderLine.objects.bulk_create(
        OrderLine(
            order=order,
            sku=s["sku"],
            name=s["name"],
            unit_price_cents=s["unitPriceCents"],
            qty=s["qty"],
        )
        for s in attempt.snapshot
    )
    attempt.status = Status.COMPLETED
    attempt.save(update_fields=["status"])
    transaction.on_commit(lambda: logger.info("order %s created from %s", order.pk, attempt.pk))
    return order


def expire_holds(now):
    """Expire every due hold, in short transactions so buyers are not kept waiting."""
    total = 0
    while expired := _expire_batch(now):
        total += expired
    if total:
        logger.info("expired %d holds", total)
    return total


@transaction.atomic
def _expire_batch(now):
    due = list(
        PaymentAttempt.objects.select_for_update()
        .filter(status=Status.PENDING, hold_expires_at__lte=now)
        .order_by("hold_expires_at", "id")[:EXPIRE_BATCH]
    )
    restock = Counter()
    for attempt in due:
        for s in attempt.snapshot:
            restock[s["sku"]] += s["qty"]
    for sku, qty in sorted(restock.items()):
        Product.objects.filter(sku=sku).update(stock=F("stock") + qty)
    return PaymentAttempt.objects.filter(pk__in=[a.pk for a in due]).update(status=Status.EXPIRED)
