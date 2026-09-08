from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from content.models import Category, Product
from floors.models import Floor, Table
from orders.models import Order, OrderItem

User = get_user_model()


class ReportsTestCase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="admin@example.com", password="s3cret-pass-phrase",
            role="admin", full_name="Admin",
        )
        self.floor = Floor.objects.create(name="Ground Floor")
        self.table = Table.objects.create(name="T1", floor=self.floor)
        self.category = Category.objects.create(name="Burgers")
        self.burger = Product.objects.create(
            name="Classic Burger", price=Decimal("150.00"), category=self.category
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def _order(self, status, amount):
        order = Order.objects.create(
            cashier=self.admin, table=self.table, status=status,
            total_amount=Decimal(amount), subtotal=Decimal(amount),
        )
        OrderItem.objects.create(order=order, product=self.burger, quantity=1)
        return order

    def test_revenue_counts_only_completed_orders(self):
        self._order(Order.Status.COMPLETED, "100.00")
        self._order(Order.Status.PENDING, "500.00")
        self._order(Order.Status.IN_PROGRESS, "900.00")
        self._order(Order.Status.CANCELLED, "700.00")

        response = self.client.get("/api/reports/summary/")
        self.assertEqual(response.status_code, 200)
        # Previously only cancelled orders were excluded, so pending and
        # in-progress tickets inflated revenue to 1500.
        self.assertEqual(Decimal(str(response.data["total_revenue"])), Decimal("100.00"))
        self.assertEqual(response.data["total_orders"], 1)

    def test_malformed_date_filters_do_not_error(self):
        self._order(Order.Status.COMPLETED, "100.00")
        for params in (
            {"from": "last-week"},
            {"to": "not-a-date"},
            {"from": "2026-13-45"},
            {"from": "", "to": ""},
        ):
            response = self.client.get("/api/reports/summary/", params)
            self.assertEqual(response.status_code, 200, params)

    def test_iso_timestamps_are_accepted(self):
        self._order(Order.Status.COMPLETED, "100.00")
        response = self.client.get(
            "/api/reports/summary/",
            {"from": "2000-01-01T00:00:00Z", "to": "2999-12-31T23:59:59Z"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Decimal(str(response.data["total_revenue"])), Decimal("100.00"))

    def test_reversed_date_range_is_normalised(self):
        self._order(Order.Status.COMPLETED, "100.00")
        response = self.client.get(
            "/api/reports/summary/", {"from": "2999-12-31", "to": "2000-01-01"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total_orders"], 1)

    def test_other_report_endpoints_respond(self):
        self._order(Order.Status.COMPLETED, "100.00")
        for path in (
            "/api/reports/sales-trend/",
            "/api/reports/top-orders/",
            "/api/reports/top-products/",
            "/api/reports/top-categories/",
        ):
            self.assertEqual(self.client.get(path).status_code, 200, path)
