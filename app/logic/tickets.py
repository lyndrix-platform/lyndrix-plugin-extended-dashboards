"""Short-lived tickets for the SSE stream.

``EventSource`` cannot send an ``Authorization`` header, and a long-lived
bearer token does not belong in a URL (access logs, browser history). A tablet
therefore asks an authenticated endpoint for a ticket and opens the stream with
``?ticket=…``. The ticket is an HMAC over its expiry and the caller's name,
valid for one minute and for the read scope only.

The key is derived from ``STORAGE_SECRET`` so a ticket minted on one cluster
instance validates on the instance the load balancer picks for the stream.
Without that secret (development) the key is random per process.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

TICKET_TTL_SECONDS = 60
MAX_TICKET_LENGTH = 1024
_CONTEXT = b"lyndrix-extended-dashboards:stream-ticket:v1"
# The value the dev compose file ships; it is public, so it is no key material.
DEV_PLACEHOLDER = "dev_secret_only"


def derive_key(storage_secret: str | None = None) -> bytes:
    material = (storage_secret if storage_secret is not None else os.environ.get("STORAGE_SECRET") or "").strip()
    if material and material != DEV_PLACEHOLDER:
        return hmac.new(material.encode("utf-8"), _CONTEXT, hashlib.sha256).digest()
    return secrets.token_bytes(32)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class TicketSigner:
    """``issue``/``verify``: the wall dashboard's ticket (user only).
    ``issue(..., claims=…)``/``verify_claims``: a ticket bound to more than the
    user (the dashboard stream binds dashboard, view and grant). The two kinds
    never validate as each other: a ticket with claims fails ``verify`` and one
    without fails ``verify_claims``."""

    def __init__(self, key: bytes | None = None, ttl: int = TICKET_TTL_SECONDS) -> None:
        self._key = key or derive_key()
        self.ttl = ttl

    def issue(self, username: str, now: float | None = None, *, claims: dict[str, str] | None = None) -> str:
        expires = int(now if now is not None else time.time()) + self.ttl
        data: dict[str, object] = {"u": username, "exp": expires}
        if claims is not None:
            data["c"] = dict(claims)
        payload = _b64(json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        signature = hmac.new(self._key, payload.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{payload}.{signature}"

    def verify(self, ticket: str | None, now: float | None = None) -> str | None:
        """The ticket's username when it is genuine, unexpired and carries no claims, else None."""
        data = self._open(ticket, now)
        if data is None or "c" in data:
            return None
        return data["u"]

    def verify_claims(self, ticket: str | None, now: float | None = None) -> tuple[str, dict[str, str]] | None:
        """``(username, claims)`` of a genuine, unexpired ticket with claims, else None."""
        data = self._open(ticket, now)
        claims = data.get("c") if data is not None else None
        if not isinstance(claims, dict) or not all(isinstance(v, str) for v in claims.values()):
            return None
        return data["u"], dict(claims)  # type: ignore[index]

    def _open(self, ticket: str | None, now: float | None) -> dict[str, object] | None:
        if not ticket or len(ticket) > MAX_TICKET_LENGTH:
            return None
        try:
            payload, signature = ticket.split(".", 1)
            expected = hmac.new(self._key, payload.encode("ascii"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                return None
            data = json.loads(_unb64(payload))
            if not isinstance(data, dict) or int(data.get("exp", 0)) < (now if now is not None else time.time()):
                return None
            username = data.get("u")
            return data if isinstance(username, str) and username else None
        except Exception:
            return None
