"""Authenticate requests to the shared DocQ&A workspace."""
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
) -> None:
    if credentials and _valid_workspace_token(credentials.credentials):
        return
    raise HTTPException(
        status_code=401,
        detail="Sign in again to access the workspace.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _valid_workspace_token(token: str) -> bool:
    secret = settings.docqa_sso_secret
    if not re.fullmatch(r"[0-9a-fA-F]{64}", secret):
        return False
    match = TOKEN_PATTERN.fullmatch(token)
    if not match:
        return False
    payload, signature = match.groups()
    digest = hmac.digest(secret.encode(), payload.encode(), hashlib.sha256)
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    if not hmac.compare_digest(signature, expected):
        return False
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return False
    return (
        isinstance(claims, dict)
        and claims.get("typ") == "workspace"
        and type(claims.get("sub")) is int
        and claims["sub"] > 0
        and type(claims.get("exp")) is int
        and claims["exp"] > time.time()
    )
