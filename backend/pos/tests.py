from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from content.models import Category, Product
from floors.models import Floor, Table
from orders.models import Order, POSSession

User = get_user_model()


class POSSessionEndpointTestCase(TestCase):
    def setUp(self):
        self.cashier = User.objects.create_user(
            email="cashier@example.com", password="s3cret-pass-phrase",
            role="cashier", full_name="Cashier",
        )
        self.chef = User.objects.create_user(
            email="chef@example.com", password="s3cret-pass-phrase",
            role="kitchen", full_name="Chef",
        )
        self.floor = Floor.objects.create(name="Ground Floor")
        self.table = Table.objects.create(name="T1", floor=self.floor)
        self.client = APIClient()
        self.client.force_authenticate(self.cashier)

    def test_opening_cash_must_be_a_number(self):
        response = self.client.post(
            "/api/pos/session/open/", {"opening_cash": "not-money"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(POSSession.objects.exists())

    def test_negative_opening_cash_is_rejected(self):
        response = self.client.post(
            "/api/pos/session/open/", {"opening_cash": "-50"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_closing_cash_is_persisted(self):
        self.client.post("/api/pos/session/open/", {"opening_cash": "100"}, format="json")
        response = self.client.post(
            "/api/pos/session/close/", {"closing_cash": "250.50"}, format="json"
        )
        self.assertEqual(response.status_code, 200)

        session = POSSession.objects.get()
        # close_session() saves a fixed field list, so the drawer count was
        # previously computed and then thrown away.
        self.assertEqual(session.closing_cash, Decimal("250.50"))
        self.assertEqual(session.opening_cash, Decimal("100.00"))
        self.assertEqual(session.status, POSSession.Status.CLOSED)

    def test_session_totals_cover_only_that_session(self):
        self.client.post("/api/pos/session/open/", {"opening_cash": "0"}, format="json")
        first = POSSession.objects.get()
        Order.objects.create(
            cashier=self.cashier, table=self.table, pos_session=first,
            status=Order.Status.COMPLETED, total_amount=Decimal("120.00"),
        )
        self.client.post("/api/pos/session/close/", {"closing_cash": "120"}, format="json")

        self.client.post("/api/pos/session/open/", {"opening_cash": "0"}, format="json")
        second = POSSession.objects.exclude(pk=first.pk).get()
        Order.objects.create(
            cashier=self.cashier, table=self.table, pos_session=second,
            status=Order.Status.COMPLETED, total_amount=Decimal("300.00"),
        )
        response = self.client.post(
            "/api/pos/session/close/", {"closing_cash": "300"}, format="json"
        )

        self.assertEqual(Decimal(str(response.data["total_sales"])), Decimal("300.00"))
        self.assertEqual(response.data["total_orders"], 1)
        first.refresh_from_db()
        self.assertEqual(first.total_sales, Decimal("120.00"))

    def test_kitchen_cannot_open_a_till_session(self):
        client = APIClient()
        client.force_authenticate(self.chef)
        response = client.post("/api/pos/session/open/", {"opening_cash": "0"}, format="json")
        self.assertEqual(response.status_code, 403)
