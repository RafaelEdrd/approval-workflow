"""Small, signed demo tokens; intentionally not an identity provider."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from fastapi import HTTPException


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(user_id: str, secret: str, expires_in: int = 3600) -> str:
    if expires_in <= 0 or expires_in > 86400:
        raise ValueError("token lifetime must be 1 to 86400 seconds")
    payload = json.dumps(
        {"sub": user_id, "exp": int(time.time()) + expires_in}, separators=(",", ":")
    ).encode()
    signature = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return f"{_encode(payload)}.{signature}"


def verify_token(token: str, secret: str) -> str:
    failure = HTTPException(status_code=401, detail="Invalid or expired access token")
    try:
        encoded, supplied = token.split(".", maxsplit=1)
        payload = _decode(encoded)
        expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied, expected):
            raise failure
        claims = json.loads(payload)
        if not isinstance(claims, dict):
            raise failure
        if not isinstance(claims.get("sub"), str) or len(claims["sub"]) != 32:
            raise failure
        if not isinstance(claims.get("exp"), int) or claims["exp"] <= time.time():
            raise failure
        return claims["sub"]
    except (ValueError, TypeError, UnicodeError, KeyError, OverflowError) as exc:
        raise failure from exc
