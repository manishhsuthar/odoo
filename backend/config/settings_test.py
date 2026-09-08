"""Test settings: in-memory sqlite and an in-memory channel layer.

Lets the suite run without Postgres or Redis.
"""

import os

os.environ.setdefault("DJANGO_DEBUG", "True")

from .settings import *  # noqa: F401,F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

CHANNEL_LAYERS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"},
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Throttling would make request-count-sensitive tests flaky. A rate of None
# means "no limit"; the keys must still exist, because ScopedRateThrottle
# raises ImproperlyConfigured when its scope has no entry at all.
REST_FRAMEWORK = {  # noqa: F405
    **REST_FRAMEWORK,  # noqa: F405
    "DEFAULT_THROTTLE_CLASSES": (),
    "DEFAULT_THROTTLE_RATES": {"anon": None, "user": None, "login": None},
}
