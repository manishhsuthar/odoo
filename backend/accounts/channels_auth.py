"""JWT authentication for Channels websocket connections.

Browsers cannot set an Authorization header on a WebSocket handshake, so the
access token is passed as a `token` query parameter and validated here. The
resolved user is placed in `scope["user"]`; consumers reject anonymous scopes.
"""

from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser


@database_sync_to_async
def _user_from_validated_token(validated_token):
    from rest_framework_simplejwt.settings import api_settings

    User = get_user_model()
    user_id = validated_token.get(api_settings.USER_ID_CLAIM)
    if user_id is None:
        return AnonymousUser()
    try:
        user = User.objects.get(**{api_settings.USER_ID_FIELD: user_id})
    except User.DoesNotExist:
        return AnonymousUser()
    if not user.is_active:
        return AnonymousUser()
    return user


class JWTAuthMiddleware(BaseMiddleware):
    async def __call__(self, scope, receive, send):
        # Import lazily so the app registry is ready before models are touched.
        from rest_framework_simplejwt.exceptions import TokenError
        from rest_framework_simplejwt.tokens import AccessToken

        scope = dict(scope)
        scope["user"] = AnonymousUser()

        raw_token = None
        query_string = scope.get("query_string", b"").decode("utf-8", "ignore")
        token_values = parse_qs(query_string).get("token")
        if token_values:
            raw_token = token_values[0]

        if raw_token is None:
            for header, value in scope.get("headers", []):
                if header == b"authorization":
                    decoded = value.decode("utf-8", "ignore")
                    if decoded.lower().startswith("bearer "):
                        raw_token = decoded[7:].strip()
                    break

        if raw_token:
            try:
                scope["user"] = await _user_from_validated_token(AccessToken(raw_token))
            except TokenError:
                scope["user"] = AnonymousUser()

        return await super().__call__(scope, receive, send)
