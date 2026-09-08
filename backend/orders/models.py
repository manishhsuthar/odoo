from decimal import Decimal, ROUND_HALF_UP

from django.db import models, transaction
from django.db.models import F
from accounts.models import User
from customers.models import Customer
from floors.models import Table
from content.models import Product
from promotions.models import Promotion, Coupon


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        IN_PROGRESS = "in_progress", "In Progress"
        READY = "ready", "Ready"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    cashier = models.ForeignKey(User, on_delete=models.PROTECT, related_name="orders")
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders")
    table = models.ForeignKey(Table, on_delete=models.PROTECT, related_name="orders")
    promotion = models.ForeignKey(Promotion, on_delete=models.SET_NULL, null=True, blank=True)
    coupon = models.ForeignKey(Coupon, on_delete=models.SET_NULL, null=True, blank=True)
    pos_session = models.ForeignKey(
        "POSSession",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders"
    )

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    notes = models.TextField(blank=True)
    kds_items = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Order #{self.id} — Table {self.table.number} ({self.status})"

    @staticmethod
    def _money(value):
        """Round to the 2 decimal places the DecimalField columns actually store."""
        return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def _discount_for(self, rule):
        """Discount contributed by a Promotion or Coupon, or zero if it does not apply."""
        if rule is None or self.subtotal < rule.min_order_amount:
            return Decimal("0")
        if rule.discount_type == "percentage":
            return self._money(self.subtotal * rule.discount_value / Decimal("100"))
        return self._money(rule.discount_value)

    def calculate_totals(self):
        if self.pk is None:
            raise ValueError("calculate_totals() requires a saved Order")

        # start=Decimal("0") matters: an order with no items previously produced
        # the int 0 and mixed int/Decimal arithmetic downstream.
        self.subtotal = self._money(
            sum((item.subtotal for item in self.items.all()), Decimal("0"))
        )

        discount = Decimal("0")

        promotion = self.promotion
        if promotion and promotion.is_active and promotion.applies_today():
            discount += self._discount_for(promotion)

        if self.coupon and self.coupon.is_valid():
            discount += self._discount_for(self.coupon)

        # A discount can never exceed the bill. Without the clamp the stored
        # discount_amount could be larger than subtotal while total_amount was
        # floored at zero, so the two columns disagreed and revenue reports
        # showed a negative effective sale.
        self.discount_amount = min(discount, self.subtotal)
        self.total_amount = self._money(self.subtotal - self.discount_amount)

        Order.objects.filter(pk=self.pk).update(
            subtotal=self.subtotal,
            discount_amount=self.discount_amount,
            total_amount=self.total_amount,
        )


class OrderItem(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PREPARING = "preparing", "Preparing"
        READY = "ready", "Ready"
        SERVED = "served", "Served"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="order_items")
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=8, decimal_places=2)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    notes = models.TextField(blank=True)
    # Set once, when stock is taken for this line. Makes deduction idempotent:
    # a chef bouncing a ticket between statuses must not draw stock twice.
    inventory_deducted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        # Capture the price only when the line is first created. Re-reading
        # product.price on every save silently re-priced historical lines
        # whenever the menu changed -- and every KDS status update calls
        # save(), so a paid order could change value after the fact.
        if self._state.adding and not self.unit_price:
            self.unit_price = self.product.price
        self.subtotal = self.unit_price * self.quantity
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product.name} x{self.quantity} — Order #{self.order.id}"


class POSSession(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    cashier = models.ForeignKey(User, on_delete=models.PROTECT, related_name="pos_sessions")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    opening_cash = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    closing_cash = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total_orders = models.PositiveIntegerField(default=0)
    total_sales = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-opened_at"]

    def __str__(self):
        return f"Session — {self.cashier.full_name} ({self.status}) {self.opened_at.strftime('%d %b %Y %H:%M')}"

    @property
    def orders_in_session(self):
        """Completed orders belonging to this session.

        Orders carry a `pos_session` FK, so match on it directly. The previous
        implementation matched on (cashier, created_at >= opened_at) with no
        upper bound, which attributed every later order by that cashier to this
        session -- so reopening a session, or closing an old one after a newer
        one had taken orders, double-counted the same revenue.
        """
        return self.orders.filter(status=Order.Status.COMPLETED)

    def close_session(self):
        from django.utils import timezone
        from django.db.models import Count, Sum

        if self.status == self.Status.CLOSED:
            raise ValueError("Session is already closed")

        result = self.orders_in_session.aggregate(
            total_sales=Sum("total_amount"),
            total_orders=Count("id"),
        )

        self.total_sales = result["total_sales"] or Decimal("0")
        self.total_orders = result["total_orders"] or 0
        self.status = self.Status.CLOSED
        self.closed_at = timezone.now()
        self.save(update_fields=["total_sales", "total_orders", "status", "closed_at"])