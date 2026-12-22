from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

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
    def post(self, request):
        serializer = PredictionInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        log = ml.predict_return_risk(
            data["email"], data["sku"], data["extraCode"], data["channel"], data["createdAt"]
        )
        return Response({"probability": log.probability, "modelVersion": log.model_version.version})
