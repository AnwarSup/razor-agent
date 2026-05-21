"""Simple auth for Razor control plane."""

from __future__ import annotations

import hmac
import os
from fastapi import Header, HTTPException


AUTH_TOKEN_ENV = "RAZOR_API_TOKEN"


def require_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.environ.get(AUTH_TOKEN_ENV, "")
    if not expected:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="invalid bearer token")
