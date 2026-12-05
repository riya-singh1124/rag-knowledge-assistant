"""Rate limiting keyed on the real visitor IP.

In production every request reaches Django through the Next.js proxy, so the
TCP peer (and X-Forwarded-For) is the proxy, not the visitor. Without this,
all visitors would share one rate-limit bucket. The proxy sends the visitor's
IP in X-Client-IP; it is trusted only when the request also carries the
correct server-side API key, so a direct caller can't spoof it.
"""
from __future__ import annotations

import hmac
import ipaddress

from django.conf import settings
from rest_framework.throttling import ScopedRateThrottle


class ClientIPScopedRateThrottle(ScopedRateThrottle):
    def get_ident(self, request) -> str:
        client_ip = request.headers.get("X-Client-IP", "").strip()
        expected = settings.API_KEY
        if client_ip and expected:
            provided = request.headers.get("X-API-Key", "")
            if hmac.compare_digest(provided.encode(), expected.encode()):
                try:
                    return str(ipaddress.ip_address(client_ip))
                except ValueError:
                    pass
        return super().get_ident(request)
