"""Shared role-based permissions.

Authorisation in this project is driven by `User.role`, not by Django's
`is_staff` flag. Only superusers created through `createsuperuser` get
`is_staff`, so DRF's built-in `IsAdminUser` (which checks `is_staff`) locks out
the admin accounts the app itself creates.
"""

from rest_framework import permissions

ADMIN = "admin"
CASHIER = "cashier"
KITCHEN = "kitchen"


def has_role(user, *roles):
    return bool(
        user
        and user.is_authenticated
        and getattr(user, "role", None) in roles
    )


class IsAdminRole(permissions.BasePermission):
    message = "Administrator role required."

    def has_permission(self, request, view):
        return has_role(request.user, ADMIN)


class IsCashierOrAdmin(permissions.BasePermission):
    message = "Cashier or administrator role required."

    def has_permission(self, request, view):
        return has_role(request.user, CASHIER, ADMIN)


class IsAdminOrReadOnly(permissions.BasePermission):
    message = "Administrator role required to modify this resource."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return has_role(request.user, ADMIN)
