"""Authenticate workspace requests and resolve the account owner ID."""
import base64
import hashlib
import hmac
import json
import re
import time

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

bearer = HTTPBearer(auto_error=False)
TOKEN_PATTERN = re.compile(r"([A-Za-z0-9_-]{1,512})\.([A-Za-z0-9_-]{43})")


def require_workspace_auth(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> int:
    """Validate the workspace credential and return its authenticated account ID."""
    user_id = (
        _workspace_user_id(credentials.credentials)
        if credentials is not None
        else None
    )
    if user_id is not None:
        return user_id
    raise HTTPException(
        status_code=401,
        detail="Sign in again to access the workspace.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _workspace_user_id(token: str) -> int | None:
    secret = settings.docqa_sso_secret
    if not re.fullmatch(r"[0-9a-fA-F]{64}", secret):
        return None
    match = TOKEN_PATTERN.fullmatch(token)
    if not match:
        return None
    payload, signature = match.groups()
    digest = hmac.digest(secret.encode(), payload.encode(), hashlib.sha256)
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, json.JSONDecodeError):
        return None
    if (
        not isinstance(claims, dict)
        or claims.get("typ") != "workspace"
        or type(claims.get("sub")) is not int
        or claims["sub"] <= 0
        or type(claims.get("exp")) is not int
        or claims["exp"] <= time.time()
    ):
        return None
    return claims["sub"]


def _valid_workspace_token(token: str) -> bool:
    """Compatibility helper retained for focused token-validation tests."""
    return _workspace_user_id(token) is not None
