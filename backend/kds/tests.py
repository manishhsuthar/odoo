from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from content.models import Category, Product
from floors.models import Floor, Table
from inventory.models import InventoryItem, InventoryLog
from orders.models import Order, OrderItem

User = get_user_model()


class KDSTestBase(TestCase):
    def setUp(self):
        self.chef = User.objects.create_user(
            email="chef@example.com", password="s3cret-pass-phrase",
            role="kitchen", full_name="Chef",
        )
        self.cashier = User.objects.create_user(
            email="cashier@example.com", password="s3cret-pass-phrase",
            role="cashier", full_name="Cashier",
        )
        self.floor = Floor.objects.create(name="Ground Floor")
        self.table = Table.objects.create(
            name="T1", number="1", floor=self.floor, capacity=4
        )
        self.category = Category.objects.create(name="Burgers")
        self.burger = Product.objects.create(
            name="Classic Burger", price=Decimal("150.00"), category=self.category
        )
        self.order = Order.objects.create(cashier=self.cashier, table=self.table)
        self.item = OrderItem.objects.create(
            order=self.order, product=self.burger, quantity=3
        )
        self.client = APIClient()
        self.client.force_authenticate(self.chef)


class InventoryDeductionTestCase(KDSTestBase):
    def setUp(self):
        super().setUp()
        self.inventory = InventoryItem.objects.create(
            product=self.burger, quantity=20, low_stock_threshold=5
        )

    def _set_preparing(self):
        return self.client.patch(
            f"/api/kds/items/{self.item.pk}/update/", {"status": "preparing"}, format="json"
        )

    def test_stock_is_deducted_once_however_often_preparing_is_sent(self):
        self.assertEqual(self._set_preparing().status_code, 200)
        self.assertEqual(self._set_preparing().status_code, 200)
        self.assertEqual(self._set_preparing().status_code, 200)

        self.inventory.refresh_from_db()
        # 20 - 3, not 20 - 9. Each PATCH used to draw stock again.
        self.assertEqual(self.inventory.quantity, 17)
        self.assertEqual(
            InventoryLog.objects.filter(
                inventory_item=self.inventory,
                action=InventoryLog.ActionType.DEDUCTION,
            ).count(),
            1,
        )

    def test_bouncing_status_does_not_rededuct(self):
        self._set_preparing()
        self.client.patch(
            f"/api/kds/items/{self.item.pk}/update/", {"status": "pending"}, format="json"
        )
        self._set_preparing()

        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.quantity, 17)

    def test_running_out_marks_the_product_unavailable(self):
        self.inventory.quantity = 3
        self.inventory.save()

        self._set_preparing()

        self.inventory.refresh_from_db()
        self.burger.refresh_from_db()
        self.assertEqual(self.inventory.quantity, 0)
        # Previously this assigned a non-existent `is_available` attribute and
        # the product stayed orderable with no stock behind it.
        self.assertFalse(self.burger.in_stock)


class KDSSearchTestCase(KDSTestBase):
    def test_search_by_number_does_not_error_and_finds_the_order(self):
        response = self.client.get("/api/kds/orders/", {"search": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_search_by_text_is_accepted(self):
        # `id__icontains` on the integer PK previously raised on Postgres.
        response = self.client.get("/api/kds/orders/", {"search": "T1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_filters_do_not_return_duplicate_orders(self):
        OrderItem.objects.create(order=self.order, product=self.burger, quantity=1)
        response = self.client.get(
            "/api/kds/orders/", {"category": self.category.pk}
        )
        self.assertEqual(response.status_code, 200)
        # Two matching items on one order must still yield one order.
        self.assertEqual(len(response.data), 1)


class KDSPermissionTestCase(KDSTestBase):
    def test_cashier_can_read_but_not_write(self):
        client = APIClient()
        client.force_authenticate(self.cashier)
        self.assertEqual(client.get("/api/kds/orders/").status_code, 200)
        response = client.patch(
            f"/api/kds/items/{self.item.pk}/update/", {"status": "ready"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_anonymous_access_is_refused(self):
        self.assertEqual(APIClient().get("/api/kds/orders/").status_code, 401)

    def test_invalid_item_status_is_rejected(self):
        response = self.client.patch(
            f"/api/kds/items/{self.item.pk}/update/", {"status": "burnt"}, format="json"
        )
        self.assertEqual(response.status_code, 400)


class KDSOrderRollupTestCase(KDSTestBase):
    def test_order_becomes_ready_when_all_items_are_ready(self):
        second = OrderItem.objects.create(
            order=self.order, product=self.burger, quantity=1
        )
        self.client.patch(
            f"/api/kds/items/{self.item.pk}/update/", {"status": "ready"}, format="json"
        )
        self.order.refresh_from_db()
        self.assertNotEqual(self.order.status, Order.Status.READY)

        self.client.patch(
            f"/api/kds/items/{second.pk}/update/", {"status": "ready"}, format="json"
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.READY)
