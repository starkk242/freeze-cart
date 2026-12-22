from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from config.errors import DomainError
from config.timeparse import parse_utc

from . import services


class LineInput(serializers.Serializer):
    sku = serializers.CharField(max_length=64)
    qty = serializers.IntegerField(max_value=2**31 - 1)


class BeginInput(serializers.Serializer):
    cartId = serializers.CharField()


class ExpireInput(serializers.Serializer):
    now = serializers.CharField()


def line_json(sku, name, unit_price_cents, qty):
    return {"sku": sku, "name": name, "unitPriceCents": unit_price_cents, "qty": qty}


def validated(serializer_class, request):
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class CartsView(APIView):
    def post(self, request):
        return Response({"id": str(services.create_cart().id)}, status=201)


class CartLinesView(APIView):
    def put(self, request, cart_id):
        cart = services.set_cart_line(cart_id, **validated(LineInput, request))
        lines = [{"sku": line.sku, "qty": line.qty} for line in cart.lines.all()]
        return Response({"id": str(cart.id), "lines": lines})


class CatalogView(APIView):
    def get(self, request, sku):
        p = services.get_product(sku)
        return Response(
            {"sku": p.sku, "name": p.name, "unitPriceCents": p.unit_price_cents, "stock": p.stock}
        )


class BeginPaymentView(APIView):
    def post(self, request):
        attempt = services.begin_payment(validated(BeginInput, request)["cartId"])
        return Response(
            {
                "id": str(attempt.id),
                "status": attempt.status,
                "amountCents": attempt.amount_cents,
                "holdExpiresAt": attempt.hold_expires_at.isoformat(),
                "lines": [
                    line_json(s["sku"], s["name"], s["unitPriceCents"], s["qty"])
                    for s in attempt.snapshot
                ],
            }
        )


class CompletePaymentView(APIView):
    def post(self, request, attempt_id):
        # request.data is never read, so no body can influence the order.
        order = services.complete_payment(attempt_id)
        return Response(
            {
                "id": str(order.id),
                "attemptId": str(order.attempt_id),
                "amountCents": order.attempt.amount_cents,
                "lines": [
                    line_json(line.sku, line.name, line.unit_price_cents, line.qty)
                    for line in order.lines.all()
                ],
            }
        )


class ExpireHoldsView(APIView):
    def post(self, request):
        try:
            now = parse_utc(validated(ExpireInput, request)["now"])
        except ValueError:
            raise DomainError("invalid_request") from None
        return Response({"expired": services.expire_holds(now)})
