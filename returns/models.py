from django.db import models
from django.db.models import Q


class HistoricalOrder(models.Model):
    # Text, not varchar(n): one over-long value must not abort a bulk import.
    order_id = models.TextField()
    email = models.TextField()
    sku = models.CharField(max_length=16)
    extra_code = models.CharField(max_length=16, null=True)
    channel = models.CharField(max_length=16)
    created_at = models.DateTimeField()
    total_cents = models.PositiveIntegerField()
    returned = models.BooleanField()

    class Meta:
        constraints = [
            # Not unique=True, which would add a second (LIKE) index we never use.
            models.UniqueConstraint(fields=["order_id"], name="unique_historical_order_id")
        ]
        indexes = [
            # prior_orders: WHERE email = ? AND created_at < ?
            models.Index(fields=["email", "created_at"], name="history_email_created")
        ]


class ModelVersion(models.Model):
    version = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    metrics = models.JSONField()
    artifact_path = models.CharField(max_length=255)  # relative to settings.MODEL_DIR
    is_active = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["is_active"], condition=Q(is_active=True), name="one_active_model"
            )
        ]


class PredictionLog(models.Model):
    model_version = models.ForeignKey(ModelVersion, on_delete=models.PROTECT)
    features = models.JSONField()
    probability = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)
