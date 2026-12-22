import uuid

from django.db import models
from django.db.models import Q


class Product(models.Model):
    sku = models.CharField(max_length=64, primary_key=True)
    name = models.CharField(max_length=200)
    unit_price_cents = models.PositiveIntegerField()
    # Positive* adds CHECK (stock >= 0): the database refuses to oversell.
    stock = models.PositiveIntegerField()


class Cart(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    updated_at = models.DateTimeField(auto_now=True)


class CartLine(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="lines", db_index=False)
    # Not a foreign key: a cart may hold a sku the catalogue has dropped, and
    # begin_payment is where that is judged (invalid_cart).
    sku = models.CharField(max_length=64)
    qty = models.IntegerField()

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["cart", "sku"], name="one_line_per_cart_and_sku")
        ]


class PaymentAttempt(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"
        COMPLETED = "completed"
        EXPIRED = "expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cart = models.ForeignKey(
        Cart, on_delete=models.PROTECT, related_name="attempts", db_index=False
    )
    status = models.CharField(max_length=16, choices=Status, default=Status.PENDING)
    amount_cents = models.PositiveBigIntegerField()
    # [{"sku", "name", "unitPriceCents", "qty"}], written once by begin_payment.
    snapshot = models.JSONField()
    hold_expires_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["cart"], condition=Q(status="pending"), name="one_pending_attempt_per_cart"
            )
        ]
        indexes = [
            models.Index(
                fields=["hold_expires_at"],
                condition=Q(status="pending"),
                name="pending_hold_expiry",
            )
        ]


class Order(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # OneToOne is the required UNIQUE constraint on the attempt id.
    attempt = models.OneToOneField(PaymentAttempt, on_delete=models.PROTECT, related_name="order")


class OrderLine(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    sku = models.CharField(max_length=64)
    name = models.CharField(max_length=200)
    unit_price_cents = models.PositiveIntegerField()
    qty = models.PositiveIntegerField()

    class Meta:
        ordering = ["id"]
