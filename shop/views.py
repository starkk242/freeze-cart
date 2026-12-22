from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from config.docs import docs
from config.errors import DomainError
from config.timeparse import parse_utc

from . import services

# Example lines shown in Swagger.
LINES = [{"sku": "lamp", "name": "Maple lamp", "unitPriceCents": 8000, "qty": 1}]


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
    @docs("Create a cart", status=201, returns={"id": "<cart id>"})
    def post(self, request):
        return Response({"id": str(services.create_cart().id)}, status=201)


class CartLinesView(APIView):
    @docs(
        "Set the quantity of a sku (0 removes it)",
        body=LineInput,
        sample={"sku": "lamp", "qty": 1},
        returns={"id": "<cart id>", "lines": [{"sku": "lamp", "qty": 1}]},
        errors={400: "invalid_cart, invalid_request", 404: "not_found"},
    )
    def put(self, request, cart_id):
        cart = services.set_cart_line(cart_id, **validated(LineInput, request))
        lines = [{"sku": line.sku, "qty": line.qty} for line in cart.lines.all()]
        return Response({"id": str(cart.id), "lines": lines})


class CatalogView(APIView):
    @docs(
        "Read a product and its stock",
        returns={"sku": "lamp", "name": "Maple lamp", "unitPriceCents": 8000, "stock": 5},
        errors={404: "not_found"},
    )
    def get(self, request, sku):
        p = services.get_product(sku)
        return Response(
            {"sku": p.sku, "name": p.name, "unitPriceCents": p.unit_price_cents, "stock": p.stock}
        )


class BeginPaymentView(APIView):
    @docs(
        "Freeze the cart and hold its stock for 15 minutes",
        body=BeginInput,
        sample={"cartId": "<cart id>"},
        returns={
            "id": "<attempt id>",
            "status": "pending",
            "amountCents": 8000,
            "holdExpiresAt": "2026-06-01T12:15:00+00:00",
            "lines": LINES,
        },
        errors={
            400: "empty_cart, invalid_cart, invalid_request",
            404: "not_found",
            409: "insufficient_stock",
        },
    )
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
    @docs(
        "Create the order from the snapshot (repeating it returns the same order)",
        returns={
            "id": "<order id>",
            "attemptId": "<attempt id>",
            "amountCents": 8000,
            "lines": LINES,
        },
        errors={404: "not_found", 409: "hold_expired"},
    )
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
    @docs(
        "Expire the holds due at a given moment and return their stock",
        body=ExpireInput,
        sample={"now": "2026-06-01T12:15:00+00:00"},
        returns={"expired": 1},
        errors={400: "invalid_request"},
    )
    def post(self, request):
        try:
            now = parse_utc(validated(ExpireInput, request)["now"])
        except ValueError:
            raise DomainError("invalid_request") from None
        return Response({"expired": services.expire_holds(now)})
