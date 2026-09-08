import logging

from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import User
from .permissions import IsAdminRole
from .serializers import (
    PasswordChangeSerializer,
    RegisterSerializer,
    SelfSerializer,
    UserSerializer,
)

logger = logging.getLogger(__name__)


class ThrottledTokenObtainPairView(TokenObtainPairView):
    """Login, rate limited so the endpoint cannot be used to guess passwords."""

    # `throttle_scope` is honoured only by ScopedRateThrottle, which is not in
    # DEFAULT_THROTTLE_CLASSES. Without naming it here the scope is silently
    # ignored and the endpoint falls back to the 60/min anon rate shared with
    # every other unauthenticated route.
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"


class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = [IsAdminRole]


class UserListView(generics.ListAPIView):
    queryset = User.objects.all().order_by("id")
    serializer_class = UserSerializer
    permission_classes = [IsAdminRole]


class UserDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [IsAdminRole]

    def perform_update(self, serializer):
        target = serializer.instance
        if target.pk == self.request.user.pk:
            # Self-service demotion or deactivation is how an install ends up
            # with no reachable administrator at all.
            new_role = serializer.validated_data.get("role", target.role)
            new_active = serializer.validated_data.get("is_active", target.is_active)
            if new_role != target.role or not new_active:
                raise PermissionDenied(
                    "You cannot change your own role or deactivate your own account."
                )
        serializer.save()

    def perform_destroy(self, instance):
        if instance.pk == self.request.user.pk:
            raise PermissionDenied("You cannot delete your own account.")
        if instance.is_superuser and not self.request.user.is_superuser:
            raise PermissionDenied("You cannot delete a superuser account.")
        instance.delete()


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(SelfSerializer(request.user).data)


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PasswordChangeSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"message": "Password updated successfully"})


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Invalidate the caller's refresh token.

        Without this the endpoint only cleared client state: the refresh token
        stayed valid for its full lifetime, so a token captured before "logout"
        could still mint new access tokens for days.
        """
        refresh_token = request.data.get("refresh") or request.data.get("refresh_token")
        if not refresh_token:
            return Response(
                {"error": "A refresh token is required to log out."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            RefreshToken(refresh_token).blacklist()
        except TokenError:
            # Already expired or blacklisted: the session is gone either way.
            pass
        return Response({"message": "Logged out successfully"})
