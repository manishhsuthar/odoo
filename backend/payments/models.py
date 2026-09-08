from decimal import Decimal

from django.db import models, transaction
from django.db.models import F

from orders.models import Order
from accounts.models import User


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        CARD = "card", "Card"
        UPI = "upi", "UPI"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"

    order = models.OneToOneField(Order, on_delete=models.PROTECT, related_name="payment")
    processed_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="payments")
    method = models.CharField(max_length=20, choices=Method.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2)
    change_returned = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    transaction_ref = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Payment for Order #{self.order.id} — {self.method} ({self.status})"

    def save(self, *args, **kwargs):
        # Auto calculate change for cash payments
        if self.method == self.Method.CASH:
            self.change_returned = max(
                self.amount_paid - self.order.total_amount, Decimal("0")
            )
        else:
            self.change_returned = Decimal("0")

        # Only the transition into "completed" should have side effects.
        # Previously every save() while status == completed re-ran them, and
        # the order-status endpoint saves the same Payment repeatedly, so a
        # coupon's used_count climbed on each call until it hit max_uses and
        # the coupon stopped working for everyone.
        became_completed = self.status == self.Status.COMPLETED
        if self.pk:
            previous_status = (
                Payment.objects.filter(pk=self.pk)
                .values_list("status", flat=True)
                .first()
            )
            became_completed = (
                self.status == self.Status.COMPLETED
                and previous_status != self.Status.COMPLETED
            )

        with transaction.atomic():
            super().save(*args, **kwargs)

            if became_completed:
                if self.order.status != Order.Status.COMPLETED:
                    self.order.status = Order.Status.COMPLETED
                    self.order.save(update_fields=["status", "updated_at"])

                if self.order.coupon_id:
                    # F() so two tills settling at once cannot lose a count to
                    # a read-modify-write race.
                    type(self.order.coupon).objects.filter(
                        pk=self.order.coupon_id
                    ).update(used_count=F("used_count") + 1)