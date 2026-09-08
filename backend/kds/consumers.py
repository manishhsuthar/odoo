import json
import logging

from channels.generic.websocket import AsyncWebsocketConsumer

logger = logging.getLogger(__name__)

# Close codes surfaced to the browser.
CLOSE_UNAUTHENTICATED = 4001
CLOSE_FORBIDDEN = 4003


class RoleGroupConsumer(AsyncWebsocketConsumer):
    """Base consumer: authenticate, authorise by role, then join one group.

    These streams carry live order and inventory data, so an unauthenticated or
    wrong-role socket is refused before `accept()` rather than after.
    """

    group_name = None
    allowed_roles = ()

    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=CLOSE_UNAUTHENTICATED)
            return

        if getattr(user, "role", None) not in self.allowed_roles:
            await self.close(code=CLOSE_FORBIDDEN)
            return

        self._joined = False
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        self._joined = True
        await self.accept()

    async def disconnect(self, close_code):
        # connect() may have closed before joining; discarding then would leak
        # an unrelated channel name into the group.
        if not getattr(self, "_joined", False):
            return
        self._joined = False
        try:
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
        except Exception:
            logger.exception("Failed to discard channel from group %s", self.group_name)

    async def receive(self, text_data=None, bytes_data=None):
        # These groups are server-broadcast only. Relaying client frames back
        # to the group would let any connected client forge order events.
        return

    async def _forward(self, event):
        try:
            await self.send(text_data=json.dumps(event["data"]))
        except Exception:
            logger.exception("Failed to send %s frame", self.group_name)


class KDSConsumer(RoleGroupConsumer):
    group_name = "kds"
    allowed_roles = ("kitchen", "admin", "cashier")

    async def kds_update(self, event):
        await self._forward(event)


class CashierConsumer(RoleGroupConsumer):
    group_name = "cashier"
    allowed_roles = ("cashier", "admin")

    async def order_ready(self, event):
        await self._forward(event)


class AdminAlertConsumer(RoleGroupConsumer):
    group_name = "admin_alerts"
    allowed_roles = ("admin",)

    async def inventory_alert(self, event):
        await self._forward(event)
