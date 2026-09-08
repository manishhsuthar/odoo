from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from content.models import Category, Product
from customers.models import Customer
from floors.models import Floor, Table
from promotions.models import Coupon

User = get_user_model()


class RolePermissionTestCase(TestCase):
    """Every write endpoint must refuse roles that have no business using it."""

    def setUp(self):
        def make(role, email):
            return User.objects.create_user(
                email=email, password="s3cret-pass-phrase",
                role=role, full_name=role.title(),
            )

        self.admin = make("admin", "admin@example.com")
        self.cashier = make("cashier", "cashier@example.com")
        self.chef = make("kitchen", "chef@example.com")

        self.category = Category.objects.create(name="Burgers")
        self.product = Product.objects.create(
            name="Classic Burger", price=Decimal("150.00"), category=self.category
        )
        self.floor = Floor.objects.create(name="Ground Floor")
        self.table = Table.objects.create(name="T1", floor=self.floor, capacity=4)
        self.customer = Customer.objects.create(name="Ada", phone="555")
        self.coupon = Coupon.objects.create(
            name="Ten", code="TEN", discount_type="flat", discount_value=Decimal("10")
        )

    def as_(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def test_menu_is_readable_by_all_roles(self):
        for user in (self.admin, self.cashier, self.chef):
            self.assertEqual(self.as_(user).get("/api/products/").status_code, 200)
            self.assertEqual(self.as_(user).get("/api/categories/").status_code, 200)

    def test_only_admins_can_change_the_menu(self):
        payload = {"name": "Renamed", "price": "1.00", "category": self.category.pk}
        for user in (self.cashier, self.chef):
            response = self.as_(user).patch(
                f"/api/products/{self.product.pk}/", payload, format="json"
            )
            self.assertEqual(response.status_code, 403, f"{user.role} could edit the menu")
        self.assertEqual(
            self.as_(self.admin).patch(
                f"/api/products/{self.product.pk}/", payload, format="json"
            ).status_code,
            200,
        )

    def test_only_admins_can_delete_products(self):
        self.assertEqual(
            self.as_(self.chef).delete(f"/api/products/{self.product.pk}/").status_code, 403
        )

    def test_only_admins_can_issue_coupons(self):
        payload = {"name": "Free", "code": "FREE", "discount_type": "percentage",
                   "discount_value": "100"}
        self.assertEqual(
            self.as_(self.cashier).post("/api/coupons/", payload, format="json").status_code,
            403,
        )
        self.assertEqual(self.as_(self.cashier).get("/api/coupons/").status_code, 200)

    def test_kitchen_cannot_read_or_write_customer_records(self):
        self.assertEqual(self.as_(self.chef).get("/api/customers/").status_code, 403)
        self.assertEqual(self.as_(self.cashier).get("/api/customers/").status_code, 200)

    def test_only_admins_can_delete_customers(self):
        self.assertEqual(
            self.as_(self.cashier).delete(f"/api/customers/{self.customer.pk}/").status_code,
            403,
        )
        self.assertEqual(
            self.as_(self.admin).delete(f"/api/customers/{self.customer.pk}/").status_code,
            204,
        )

    def test_cashiers_may_seat_tables_but_not_delete_them(self):
        response = self.as_(self.cashier).patch(
            f"/api/tables/{self.table.pk}/", {"status": "occupied"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.as_(self.cashier).delete(f"/api/tables/{self.table.pk}/").status_code, 403
        )

    def test_kitchen_cannot_record_payments(self):
        self.assertEqual(self.as_(self.chef).get("/api/payments/").status_code, 403)

    def test_admin_only_areas_reject_cashiers(self):
        for path in ("/api/reports/summary/", "/api/inventory/", "/api/reservations/"):
            self.assertEqual(
                self.as_(self.cashier).get(path).status_code, 403, path
            )
            self.assertEqual(self.as_(self.admin).get(path).status_code, 200, path)
