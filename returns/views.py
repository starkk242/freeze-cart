from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from config.docs import docs
from config.errors import DomainError

from . import ml


class PredictionInput(serializers.Serializer):
    """Shape only; the values are judged by returns.cleaning."""

    email = serializers.CharField(allow_blank=True)
    sku = serializers.CharField(allow_blank=True)
    extraCode = serializers.CharField(allow_blank=True, allow_null=True, default=None)
    channel = serializers.CharField(allow_blank=True)
    createdAt = serializers.CharField(allow_blank=True)


class ActiveModelView(APIView):
    @docs(
        "Read the active model version",
        returns={
            "version": "<version>",
            "createdAt": "2026-06-01T12:00:00+00:00",
            "metrics": {"rows": 112, "holdoutAuc": 0.67},
        },
        errors={404: "no_active_model"},
    )
    def get(self, request):
        active = ml.active_version()
        if active is None:
            raise DomainError("no_active_model")
        return Response(
            {
                "version": active.version,
                "createdAt": active.created_at.isoformat(),
                "metrics": active.metrics,
            }
        )


class ReturnRiskView(APIView):
    @docs(
        "Predict how likely an order is to be returned",
        body=PredictionInput,
        sample={
            "email": "new@example.com",
            "sku": "lamp",
            "extraCode": None,
            "channel": "app",
            "createdAt": "2026-07-01T22:15:00Z",
        },
        returns={"probability": 0.123, "modelVersion": "<version>"},
        errors={
            400: "unknown_item, invalid_email, extra_not_allowed, bad_channel, bad_date, "
            "invalid_request",
            503: "model_not_trained, model_unavailable",
        },
    )
    def post(self, request):
        serializer = PredictionInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        log = ml.predict_return_risk(
            data["email"], data["sku"], data["extraCode"], data["channel"], data["createdAt"]
        )
        return Response({"probability": log.probability, "modelVersion": log.model_version.version})
