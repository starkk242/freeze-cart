from collections import Counter
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from config.errors import DomainError

from .models import Cart, CartLine, Order, OrderLine, PaymentAttempt, Product

HOLD = timedelta(minutes=15)
Status = PaymentAttempt.Status

# Lock order everywhere: cart or attempt first, then products by sku. Keeping
# to it is what prevents deadlocks between begin, complete and expire.


def _get(queryset, pk):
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
