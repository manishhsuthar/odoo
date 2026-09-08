import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models import Q
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import has_role
from inventory.utils import deduct_inventory
from orders.models import Order, OrderItem

from .serializers import KDSOrderItemSerializer, KDSOrderSerializer

logger = logging.getLogger(__name__)


class IsKDSReadOrKitchenWrite(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return has_role(request.user, "kitchen", "admin", "cashier")
        return has_role(request.user, "kitchen", "admin")


def kds_queryset():
    """Orders with everything the KDS serializer reads already joined."""
    return Order.objects.select_related("table", "table__floor").prefetch_related(
        "items__product__category"
    )


class KDSOrderListView(generics.ListAPIView):
    serializer_class = KDSOrderSerializer
    permission_classes = [IsKDSReadOrKitchenWrite]

    def get_queryset(self):
        queryset = kds_queryset().filter(
            status__in=[Order.Status.PENDING, Order.Status.IN_PROGRESS]
        )

        tab = self.request.query_params.get("tab")
        if tab == "to_cook":
            queryset = queryset.filter(status=Order.Status.PENDING)
        elif tab == "preparing":
            queryset = queryset.filter(status=Order.Status.IN_PROGRESS)

        search = self.request.query_params.get("search")
        if search:
            search = search.strip()
            # `id__icontains` was applied to an integer primary key, which
            # Postgres rejects outright, so search 500'd on every query. Match
            # the id only when the term is actually a number.
            criteria = Q(table__number__icontains=search) | Q(table__name__icontains=search)
            if search.isdigit():
                criteria |= Q(id=int(search))
            # A single filter with Q, not two ORed querysets: the old form
            # joined the item table twice and returned duplicate orders.
            queryset = queryset.filter(criteria)

        category_id = self.request.query_params.get("category")
        if category_id:
            queryset = queryset.filter(items__product__category_id=category_id)

        product_id = self.request.query_params.get("product")
        if product_id:
            queryset = queryset.filter(items__product_id=product_id)

        return queryset.distinct()


class KDSOrderDetailView(generics.RetrieveAPIView):
    serializer_class = KDSOrderSerializer
    permission_classes = [IsKDSReadOrKitchenWrite]

    def get_queryset(self):
        return kds_queryset()


class KDSDashboardView(APIView):
    permission_classes = [IsKDSReadOrKitchenWrite]

    def get(self, request):
        open_orders = Order.objects.filter(
            status__in=[Order.Status.PENDING, Order.Status.IN_PROGRESS]
        )
        preparing = kds_queryset().filter(status=Order.Status.IN_PROGRESS)
        completed_count = Order.objects.filter(status=Order.Status.COMPLETED).count()

        return Response({
            "counts": {
                "all": open_orders.count(),
                "preparing": preparing.count(),
                "completed": completed_count,
            },
            "preparing_orders": KDSOrderSerializer(preparing, many=True).data,
            "completed_count_for_reports": completed_count,
        })


def _broadcast(group, message_type, payload):
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    try:
        async_to_sync(channel_layer.group_send)(
            group, {"type": message_type, "data": payload}
        )
    except Exception as e:
        logger.warning("Failed to send %s update via WebSocket: %s", group, e)


class KDSUpdateItemView(APIView):
    permission_classes = [IsKDSReadOrKitchenWrite]

    def patch(self, request, item_pk):
        new_status = request.data.get("status")
        valid_statuses = OrderItem.Status.values
        if new_status not in valid_statuses:
            return Response(
                {"error": f"Invalid status. Choose from {valid_statuses}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            try:
                item = OrderItem.objects.select_for_update().select_related(
                    "order", "order__table", "order__table__floor"
                ).get(pk=item_pk)
            except OrderItem.DoesNotExist:
                return Response({"error": "Item not found"}, status=status.HTTP_404_NOT_FOUND)

            # deduct_inventory is idempotent, so re-sending "preparing" no
            # longer draws stock a second time.
            if new_status == OrderItem.Status.PREPARING:
                deduct_inventory(item, performed_by=request.user)

            item.status = new_status
            item.save(update_fields=["status"])

            order = item.order
            statuses = list(order.items.values_list("status", flat=True))

            if statuses and all(s == OrderItem.Status.READY for s in statuses):
                order_status = Order.Status.READY
            elif any(s == OrderItem.Status.PREPARING for s in statuses):
                order_status = Order.Status.IN_PROGRESS
            else:
                order_status = order.status

            became_ready = (
                order_status == Order.Status.READY and order.status != Order.Status.READY
            )
            if order_status != order.status:
                order.status = order_status
                order.save(update_fields=["status", "updated_at"])

        # Broadcast after the transaction commits, so listeners that read back
        # cannot observe state that has not landed yet.
        if became_ready:
            _broadcast("cashier", "order_ready", {
                "type": "ORDER_READY",
                "order_id": order.id,
                "table_number": order.table.number,
                "floor_name": order.table.floor.name,
                "message": f"Order #{order.id} — Table {order.table.number} is ready!",
            })

        _broadcast("kds", "kds_update", {
            "type": "ITEM_UPDATED",
            "order_id": order.id,
            "item_id": item.id,
            "item_status": item.status,
            "order_status": order.status,
        })

        return Response(KDSOrderItemSerializer(item).data)
