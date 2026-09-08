from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.test import APIClient

User = get_user_model()

# DRF reads THROTTLE_RATES into a class attribute at import time, so
# override_settings(REST_FRAMEWORK=...) does not reach it. Patch the attribute
# the throttle actually consults.
throttled_at = lambda rate: mock.patch.dict(  # noqa: E731
    SimpleRateThrottle.THROTTLE_RATES, {"login": rate}
)


class LoginThrottleTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="cashier@example.com", password="s3cret-pass-phrase",
            role="cashier", full_name="Cashier",
        )
        self.client = APIClient()

    def tearDown(self):
        cache.clear()

    def _attempt(self, password="wrong-password"):
        return self.client.post(
            "/api/auth/login/",
            {"email": self.user.email, "password": password},
            format="json",
        ).status_code

    def test_repeated_password_guesses_are_throttled(self):
        with throttled_at("5/min"):
            seen = [self._attempt() for _ in range(8)]
        # `throttle_scope` is honoured only by ScopedRateThrottle. When that
        # class is not attached the scope is ignored and every attempt returns
        # 401 forever, leaving the endpoint open to brute force.
        self.assertIn(429, seen, f"login was never throttled: {seen}")
        self.assertEqual(seen[0], 401)

    def test_throttle_also_blocks_the_correct_password(self):
        with throttled_at("5/min"):
            for _ in range(8):
                self._attempt()
            # Once throttled, a valid credential must not slip through.
            self.assertEqual(self._attempt("s3cret-pass-phrase"), 429)

    def test_login_view_attaches_the_scoped_throttle(self):
        from rest_framework.throttling import ScopedRateThrottle

        from .views import ThrottledTokenObtainPairView

        # throttle_scope alone does nothing: the scope is only honoured when
        # ScopedRateThrottle is among the view's throttle classes.
        self.assertEqual(ThrottledTokenObtainPairView.throttle_scope, "login")
        self.assertIn(ScopedRateThrottle, ThrottledTokenObtainPairView.throttle_classes)


class LogoutTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="cashier@example.com", password="s3cret-pass-phrase",
            role="cashier", full_name="Cashier",
        )
        self.client = APIClient()

    def _login(self):
        response = self.client.post(
            "/api/auth/login/",
            {"email": self.user.email, "password": "s3cret-pass-phrase"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        return response.data["access"], response.data["refresh"]

    def test_refresh_token_is_blacklisted_on_logout(self):
        access, refresh = self._login()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

        self.assertEqual(
            self.client.post("/api/auth/logout/", {"refresh": refresh},
                             format="json").status_code, 200
        )

        self.client.credentials()
        after = self.client.post(
            "/api/auth/token/refresh/", {"refresh": refresh}, format="json"
        )
        # Previously logout was a no-op and this still returned 200.
        self.assertEqual(after.status_code, 401)

    def test_logout_requires_the_refresh_token(self):
        access, _ = self._login()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(self.client.post("/api/auth/logout/", {},
                                          format="json").status_code, 400)

    def test_refresh_rotates_and_retires_the_old_token(self):
        _, refresh = self._login()
        first = self.client.post(
            "/api/auth/token/refresh/", {"refresh": refresh}, format="json"
        )
        self.assertEqual(first.status_code, 200)
        self.assertIn("refresh", first.data)
        self.assertNotEqual(first.data["refresh"], refresh)

        # The consumed token must not work a second time.
        replay = self.client.post(
            "/api/auth/token/refresh/", {"refresh": refresh}, format="json"
        )
        self.assertEqual(replay.status_code, 401)
