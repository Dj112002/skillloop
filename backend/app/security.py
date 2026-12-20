"""Server-issued session tokens.

A session id is 192 bits of randomness. The client receives `<id>.<hmac>` so a
token cannot be forged or altered without APP_SECRET.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets

_SID_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")


def new_session_id() -> str:
    return secrets.token_urlsafe(24)  # 32 url-safe chars


def sign(session_id: str, secret: str) -> str:
    mac = hmac.new(secret.encode(), session_id.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{session_id}.{mac}"


def verify(token: str | None, secret: str) -> str | None:
    """Return the session id if the token is valid, else None."""
    if not token or token.count(".") != 1:
        return None
    sid, mac = token.split(".")
    if not _SID_RE.match(sid):
        return None
    expected = sign(sid, secret).split(".")[1]
    if not hmac.compare_digest(mac, expected):
        return None
    return sid


def is_safe_session_id(session_id: str) -> bool:
    """Used before building an OData filter string for Azure AI Search."""
    return bool(_SID_RE.match(session_id))
