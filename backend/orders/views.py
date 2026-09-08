import logging

from django.db import transaction
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminRole, IsCashierOrAdmin
from payments.models import Payment

from .models import Order, POSSession
from .serializers import OrderItemSerializer, OrderSerializer

logger = logging.getLogger(__name__)

# Frontend vocabulary -> Order.Status. Anything outside this map is rejected;
# previously an unrecognised value was written straight to the column, so a
# typo or a hostile client could park an order in a status no view queries.
STATUS_ALIASES = {
    "paid": Order.Status.COMPLETED,
    "completed": Order.Status.COMPLETED,
    "unpaid": Order.Status.PENDING,
    "pending": Order.Status.PENDING,
    "in_progress": Order.Status.IN_PROGRESS,
    "preparing": Order.Status.IN_PROGRESS,
    "ready": Order.Status.READY,
    "cancelled": Order.Status.CANCELLED,
}

PAYMENT_METHODS = {choice.value for choice in Payment.Method}


def order_queryset():
    """Every field OrderSerializer touches, fetched up front.

    The serializer reads table, coupon, payment and each item's product. Without
    this the order list issued roughly 4 queries per order, so a day's tickets
    turned one request into thousands of round trips.
    """
    return (
        Order.objects.select_related("table", "table__floor", "customer", "coupon", "payment")
        .prefetch_related("items__product")
    )


class OrderListCreateView(generics.ListCreateAPIView):
    serializer_class = OrderSerializer
    permission_classes = [IsCashierOrAdmin]

    def get_queryset(self):
        return order_queryset()

    def perform_create(self, serializer):
        # Attach the cashier's open till session so session cash-up totals
        # include orders taken through this endpoint, not just the POS one.
        session = POSSession.objects.filter(
            cashier=self.request.user, status=POSSession.Status.OPEN
        ).first()
        serializer.save(cashier=self.request.user, pos_session=session)


class OrderDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = OrderSerializer
    permission_classes = [IsCashierOrAdmin]

    def get_queryset(self):
        return order_queryset()

    def get_permissions(self):
        # Deleting an order destroys financial history; admins only.
        if self.request.method == "DELETE":
            return [IsAdminRole()]
        return super().get_permissions()


class OrderStatusUpdateView(APIView):
    permission_classes = [IsCashierOrAdmin]

    def patch(self, request, pk):
        try:
            order = order_queryset().get(pk=pk)
        except Order.DoesNotExist:
            return Response({"error": "Order not found"}, status=status.HTTP_404_NOT_FOUND)

        raw_status = request.data.get("status")
        raw_method = request.data.get("payment_method")

        new_status = None
        if raw_status:
            new_status = STATUS_ALIASES.get(str(raw_status).strip().lower())
            if new_status is None:
                return Response(
                    {"error": f"Unknown status '{raw_status}'.",
                     "allowed": sorted(STATUS_ALIASES)},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        method = None
        if raw_method and raw_method != "-":
            method = str(raw_method).strip().lower()
            if method not in PAYMENT_METHODS:
                return Response(
                    {"error": f"Unknown payment method '{raw_method}'.",
                     "allowed": sorted(PAYMENT_METHODS)},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        settling = method is not None or new_status == Order.Status.COMPLETED
        reverting = new_status == Order.Status.PENDING and method is None

        with transaction.atomic():
            # Lock the row so two tills cannot settle the same ticket at once.
            order = Order.objects.select_for_update().get(pk=order.pk)

            if settling:
                # Amount comes from the order, never from the request body.
                payment, created = Payment.objects.get_or_create(
                    order=order,
                    defaults={
                        "processed_by": request.user,
                        "method": method or Payment.Method.CASH,
                        "status": Payment.Status.COMPLETED,
                        "amount_paid": order.total_amount,
                    },
                )
                if not created:
                    payment.method = method or payment.method
                    payment.status = Payment.Status.COMPLETED
                    payment.amount_paid = order.total_amount
                    payment.processed_by = request.user
                    payment.save()
                order.status = Order.Status.COMPLETED

            elif reverting:
                # Mark the payment refunded rather than deleting it. The old
                # code removed the row outright, erasing the audit trail of a
                # settlement that really happened.
                Payment.objects.filter(order=order).exclude(
                    status=Payment.Status.REFUNDED
                ).update(status=Payment.Status.REFUNDED)
                order.status = Order.Status.PENDING

            elif new_status is not None:
                order.status = new_status

            order.save(update_fields=["status", "updated_at"])

        return Response(OrderSerializer(order_queryset().get(pk=order.pk)).data)
