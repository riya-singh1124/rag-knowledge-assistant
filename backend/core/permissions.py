from __future__ import annotations

import hmac

from django.conf import settings
from rest_framework.permissions import BasePermission


class HasApiKey(BasePermission):
    """Require `X-API-Key` when API_KEY is set in the environment.

    The browser never sees this key: the Next.js server-side proxy adds it.
    Comparison is constant-time to avoid timing side channels.
    """

    message = "Missing or invalid API key."

    def has_permission(self, request, view) -> bool:
        expected = settings.API_KEY
        if not expected:
            return True
        provided = request.headers.get("X-API-Key", "")
        return hmac.compare_digest(provided.encode(), expected.encode())
