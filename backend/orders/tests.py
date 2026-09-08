from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.request import Request
from rest_framework.parsers import JSONParser

from content.models import Category, Product
from floors.models import Floor, Table
from orders.models import Order, OrderItem, POSSession
from orders.serializers import OrderSerializer
from payments.models import Payment
from promotions.models import Coupon

User = get_user_model()


def drf_request(factory, path, data, user):
    """APIRequestFactory yields a WSGIRequest; serializers need `.data`."""
    request = Request(factory.post(path, data, format="json"), parsers=[JSONParser()])
    request.user = user
    return request


class OrderTestBase(TestCase):
    def setUp(self):
        self.cashier = User.objects.create_user(
            email="cashier@example.com",
            password="s3cret-pass-phrase",
            role="cashier",
            full_name="Test Cashier",
        )
        self.floor = Floor.objects.create(name="Ground Floor")
        self.table = Table.objects.create(name="Table 5", floor=self.floor, capacity=4)
        self.category = Category.objects.create(name="Burgers", is_active=True)
        self.burger = Product.objects.create(
            name="Classic Burger", price=Decimal("150.00"),
            category=self.category, in_stock=True,
        )
        self.fries = Product.objects.create(
            name="French Fries", price=Decimal("80.00"),
            category=self.category, in_stock=True,
        )
        self.factory = APIRequestFactory()


class KDSOrderEditTestCase(OrderTestBase):
    def test_create_order_sets_kds_items(self):
        request = drf_request(self.factory, "/api/orders/", {
            "table": "Table 5",
            "amount": "230.00",
            "items": "1 x Classic Burger, 1 x French Fries",
            "status": "Unpaid",
        }, self.cashier)

        serializer = OrderSerializer(data=request.data, context={"request": request})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        order = serializer.save(cashier=self.cashier)

        self.assertEqual(order.items.count(), 2)
        self.assertEqual(order.kds_items, "1 x Classic Burger, 1 x French Fries")

    def test_update_order_reports_only_the_added_items(self):
        create = drf_request(self.factory, "/api/orders/", {
            "table": "Table 5", "amount": "150.00",
            "items": "1 x Classic Burger", "status": "Unpaid",
        }, self.cashier)
        serializer = OrderSerializer(data=create.data, context={"request": create})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        order = serializer.save(cashier=self.cashier)

        update = drf_request(self.factory, "/api/orders/", {
            "table": "Table 5", "amount": "230.00",
            "items": "1 x Classic Burger, 1 x French Fries", "status": "Unpaid",
        }, self.cashier)
        serializer = OrderSerializer(
            order, data=update.data, partial=True, context={"request": update}
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        order = serializer.save()

        self.assertEqual(order.items.count(), 2)
        # The kitchen should only be told about the newly added line.
        self.assertIn("French Fries", order.kds_items)
        self.assertNotIn("Classic Burger", order.kds_items)


class ClientSuppliedTotalsTestCase(OrderTestBase):
    def test_client_cannot_dictate_the_order_amount(self):
        # A full basket submitted with amount=1.00. The server must price it
        # from the menu (150 + 80) rather than believing the caller.
        request = drf_request(self.factory, "/api/orders/", {
            "table": "Table 5",
            "amount": "1.00",
            "discountAmount": "999.00",
            "items": "1 x Classic Burger, 1 x French Fries",
            "status": "Paid",
            "paymentMethod": "cash",
        }, self.cashier)
        serializer = OrderSerializer(data=request.data, context={"request": request})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        order = serializer.save(cashier=self.cashier)
        order.refresh_from_db()

        self.assertEqual(order.subtotal, Decimal("230.00"))
        self.assertEqual(order.total_amount, Decimal("230.00"))
        self.assertEqual(order.discount_amount, Decimal("0.00"))
        self.assertEqual(order.payment.amount_paid, Decimal("230.00"))

    def test_unknown_table_name_does_not_hijack_another_table(self):
        other = Table.objects.create(name="Table 9", floor=self.floor, capacity=2)
        request = drf_request(self.factory, "/api/orders/", {
            "table": "Takeaway", "amount": "0", "items": "1 x French Fries",
            "status": "Unpaid",
        }, self.cashier)
        serializer = OrderSerializer(data=request.data, context={"request": request})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        order = serializer.save(cashier=self.cashier)

        # Previously this fell back to Table.objects.first().
        self.assertEqual(order.table.name, "Takeaway")
        self.assertNotIn(order.table_id, {self.table.pk, other.pk})


class OrderTotalsTestCase(OrderTestBase):
    def _order(self):
        return Order.objects.create(cashier=self.cashier, table=self.table)

    def test_empty_order_totals_are_decimal_zero(self):
        order = self._order()
        order.calculate_totals()
        # Regression: sum() with no start returned the int 0.
        self.assertEqual(order.subtotal, Decimal("0.00"))
        self.assertIsInstance(order.subtotal, Decimal)
        self.assertEqual(order.total_amount, Decimal("0.00"))

    def test_discount_is_capped_at_the_subtotal(self):
        order = self._order()
        OrderItem.objects.create(order=order, product=self.fries, quantity=1)  # 80.00
        order.coupon = Coupon.objects.create(
            name="Huge", code="HUGE", discount_type="flat",
            discount_value=Decimal("500.00"),
        )
        order.save()
        order.calculate_totals()

        self.assertEqual(order.subtotal, Decimal("80.00"))
        # Previously discount_amount stayed 500.00 while total_amount floored
        # at 0, so the two columns disagreed.
        self.assertEqual(order.discount_amount, Decimal("80.00"))
        self.assertEqual(order.total_amount, Decimal("0.00"))

    def test_percentage_discount_is_rounded_to_two_places(self):
        order = self._order()
        OrderItem.objects.create(order=order, product=self.burger, quantity=1)  # 150.00
        order.coupon = Coupon.objects.create(
            name="Third off", code="THIRD", discount_type="percentage",
            discount_value=Decimal("33.33"),
        )
        order.save()
        order.calculate_totals()

        self.assertEqual(order.discount_amount, Decimal("50.00"))
        self.assertEqual(order.total_amount, Decimal("100.00"))

    def test_item_price_is_not_rewritten_when_the_menu_changes(self):
        order = self._order()
        item = OrderItem.objects.create(order=order, product=self.burger, quantity=2)
        self.assertEqual(item.unit_price, Decimal("150.00"))

        self.burger.price = Decimal("999.00")
        self.burger.save()

        # A KDS status change saves the item; it must not re-price the line.
        item.status = OrderItem.Status.PREPARING
        item.save()
        item.refresh_from_db()

        self.assertEqual(item.unit_price, Decimal("150.00"))
        self.assertEqual(item.subtotal, Decimal("300.00"))


class POSSessionTestCase(OrderTestBase):
    def test_close_session_counts_only_its_own_orders(self):
        first = POSSession.objects.create(cashier=self.cashier)
        order_a = Order.objects.create(
            cashier=self.cashier, table=self.table, pos_session=first,
            status=Order.Status.COMPLETED, total_amount=Decimal("100.00"),
        )
        first.close_session()

        second = POSSession.objects.create(cashier=self.cashier)
        Order.objects.create(
            cashier=self.cashier, table=self.table, pos_session=second,
            status=Order.Status.COMPLETED, total_amount=Decimal("250.00"),
        )
        second.close_session()

        first.refresh_from_db()
        second.refresh_from_db()

        # Previously both sessions matched on (cashier, created_at >= opened_at),
        # so the first session's totals swallowed the second session's orders.
        self.assertEqual(first.total_orders, 1)
        self.assertEqual(first.total_sales, Decimal("100.00"))
        self.assertEqual(second.total_orders, 1)
        self.assertEqual(second.total_sales, Decimal("250.00"))
        self.assertEqual(order_a.pos_session_id, first.pk)

    def test_a_session_cannot_be_closed_twice(self):
        session = POSSession.objects.create(cashier=self.cashier)
        session.close_session()
        with self.assertRaises(ValueError):
            session.close_session()


class CouponUsageTestCase(OrderTestBase):
    def test_repeated_payment_saves_count_the_coupon_once(self):
        coupon = Coupon.objects.create(
            name="Ten off", code="TEN", discount_type="flat",
            discount_value=Decimal("10.00"), max_uses=5,
        )
        order = Order.objects.create(
            cashier=self.cashier, table=self.table,
            coupon=coupon, total_amount=Decimal("90.00"),
        )
        payment = Payment.objects.create(
            order=order, processed_by=self.cashier, method="cash",
            status=Payment.Status.COMPLETED, amount_paid=Decimal("90.00"),
        )

        # The order-status endpoint re-saves the same completed payment.
        payment.save()
        payment.save()

        coupon.refresh_from_db()
        self.assertEqual(coupon.used_count, 1)

    def test_cash_change_is_never_negative(self):
        order = Order.objects.create(
            cashier=self.cashier, table=self.table, total_amount=Decimal("90.00"),
        )
        payment = Payment.objects.create(
            order=order, processed_by=self.cashier, method="cash",
            status=Payment.Status.PENDING, amount_paid=Decimal("50.00"),
        )
        self.assertEqual(payment.change_returned, Decimal("0"))


class PermissionTestCase(OrderTestBase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user(
            email="admin@example.com", password="s3cret-pass-phrase",
            role="admin", full_name="Role Admin",
        )
        self.client = APIClient()

    def test_anonymous_requests_are_rejected(self):
        self.assertEqual(self.client.get("/api/orders/").status_code, 401)
        self.assertEqual(self.client.get("/api/products/").status_code, 401)
        self.assertEqual(self.client.get("/api/auth/users/").status_code, 401)

    def test_role_admin_can_manage_users_without_is_staff(self):
        # Regression: these views used IsAdminUser (is_staff), which no
        # app-created admin ever has.
        self.assertFalse(self.admin.is_staff)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get("/api/auth/users/").status_code, 200)

    def test_cashier_cannot_manage_users(self):
        self.client.force_authenticate(self.cashier)
        self.assertEqual(self.client.get("/api/auth/users/").status_code, 403)

    def test_user_cannot_change_their_own_role_via_me(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["role"], "cashier")

    def test_admin_cannot_demote_themselves(self):
        self.client.force_authenticate(self.admin)
        response = self.client.patch(
            f"/api/auth/users/{self.admin.pk}/", {"role": "cashier"}, format="json"
        )
        self.assertEqual(response.status_code, 403)
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, "admin")

    def test_weak_passwords_are_rejected_on_register(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post("/api/auth/register/", {
            "email": "new@example.com", "full_name": "New Hire",
            "role": "cashier", "password": "1234",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)


class OrderStatusEndpointTestCase(OrderTestBase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(self.cashier)
        self.order = Order.objects.create(
            cashier=self.cashier, table=self.table, total_amount=Decimal("230.00")
        )

    def _url(self):
        return f"/api/orders/{self.order.pk}/status/"

    def test_unknown_status_is_rejected(self):
        response = self.client.patch(self._url(), {"status": "banana"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.order.refresh_from_db()
        # Previously "banana" was written straight into the column.
        self.assertEqual(self.order.status, Order.Status.PENDING)

    def test_unknown_payment_method_is_rejected(self):
        response = self.client.patch(
            self._url(), {"status": "paid", "payment_method": "bitcoin"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Payment.objects.filter(order=self.order).exists())

    def test_settling_records_the_order_total_not_a_client_amount(self):
        response = self.client.patch(
            self._url(),
            {"status": "paid", "payment_method": "cash", "amount_paid": "1.00"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        payment = Payment.objects.get(order=self.order)
        self.assertEqual(payment.amount_paid, Decimal("230.00"))

    def test_reverting_to_unpaid_refunds_rather_than_deletes_the_payment(self):
        self.client.patch(
            self._url(), {"status": "paid", "payment_method": "cash"}, format="json"
        )
        self.client.patch(self._url(), {"status": "unpaid"}, format="json")

        payment = Payment.objects.filter(order=self.order).first()
        # The audit trail must survive; the old code deleted the row.
        self.assertIsNotNone(payment)
        self.assertEqual(payment.status, Payment.Status.REFUNDED)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PENDING)

    def test_kitchen_staff_cannot_change_order_status(self):
        chef = User.objects.create_user(
            email="chef@example.com", password="s3cret-pass-phrase",
            role="kitchen", full_name="Chef",
        )
        client = APIClient()
        client.force_authenticate(chef)
        response = client.patch(self._url(), {"status": "paid"}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_only_admins_can_delete_an_order(self):
        response = self.client.delete(f"/api/orders/{self.order.pk}/")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Order.objects.filter(pk=self.order.pk).exists())


class OrderListQueryCountTestCase(OrderTestBase):
    def test_order_list_does_not_scale_queries_with_row_count(self):
        client = APIClient()
        client.force_authenticate(self.cashier)

        def make_orders(n):
            for _ in range(n):
                order = Order.objects.create(cashier=self.cashier, table=self.table)
                OrderItem.objects.create(order=order, product=self.burger, quantity=1)
                OrderItem.objects.create(order=order, product=self.fries, quantity=2)

        make_orders(2)
        with self.assertNumQueries(3) as first:
            self.assertEqual(client.get("/api/orders/").status_code, 200)

        make_orders(8)
        with self.assertNumQueries(len(first.captured_queries)):
            self.assertEqual(client.get("/api/orders/").status_code, 200)
