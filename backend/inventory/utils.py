import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

logger = logging.getLogger(__name__)


def _notify_admins(payload):
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    try:
        async_to_sync(channel_layer.group_send)(
            "admin_alerts", {"type": "inventory_alert", "data": payload}
        )
    except Exception as e:
        logger.warning("Failed to send inventory alert: %s", e)


def deduct_inventory(order_item, performed_by=None):
    """Take stock for one order line, exactly once.

    Returns True if stock was taken. Callers previously invoked this on every
    transition to "preparing", so re-sending the same status drew stock again;
    the `inventory_deducted` flag now makes it idempotent. The row is also
    locked for the read-modify-write, which a bare `quantity - n` assignment
    lost whenever two tickets used the same ingredient at once.
    """
    from .models import InventoryItem, InventoryLog

    with transaction.atomic():
        item = (
            type(order_item).objects.select_for_update()
            .filter(pk=order_item.pk)
            .first()
        )
        if item is None or item.inventory_deducted:
            return False

        inventory = (
            InventoryItem.objects.select_for_update()
            .filter(product_id=item.product_id)
            .first()
        )
        if inventory is None:
            # Product is not stock-tracked. Mark it done so we stop re-checking.
            type(order_item).objects.filter(pk=item.pk).update(inventory_deducted=True)
            return False

        quantity_before = inventory.quantity
        inventory.quantity = max(inventory.quantity - item.quantity, 0)
        inventory.save(update_fields=["quantity", "updated_at"])

        InventoryLog.objects.create(
            inventory_item=inventory,
            action=InventoryLog.ActionType.DEDUCTION,
            quantity_changed=-(quantity_before - inventory.quantity),
            quantity_before=quantity_before,
            quantity_after=inventory.quantity,
            note=f"Auto deducted when chef started preparing Order #{item.order_id}",
            performed_by=performed_by,
        )

        type(order_item).objects.filter(pk=item.pk).update(inventory_deducted=True)
        order_item.inventory_deducted = True

        out_of_stock = inventory.is_out_of_stock()
        low_stock = inventory.is_low_stock()
        if out_of_stock:
            inventory.product.in_stock = False
            inventory.product.save(update_fields=["in_stock"])

    # Notify outside the transaction: a websocket failure must not roll back
    # a stock movement that has already happened.
    if out_of_stock:
        _notify_admins({
            "type": "OUT_OF_STOCK",
            "product": inventory.product.name,
            "quantity": inventory.quantity,
            "message": f"❌ Out of Stock: {inventory.product.name}",
        })
    elif low_stock:
        _notify_admins({
            "type": "LOW_STOCK",
            "product": inventory.product.name,
            "quantity": inventory.quantity,
            "message": f"⚠️ Low Stock: {inventory.product.name} — {inventory.quantity} remaining",
        })

    return True
