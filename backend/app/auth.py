"""Validate workspace credentials issued by the PHP auth portal."""

import base64
import hmac
import json
import re
import time

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

bearer = HTTPBearer(auto_error=False)


def require_workspace_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> int:
    unauthorized = HTTPException(
        status_code=401,
        detail="Sign in through the Auth Portal to access the workspace.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized

    secret = settings.docqa_sso_secret
    if not re.fullmatch(r"[a-fA-F0-9]{64}", secret):
        raise HTTPException(503, "Workspace authentication is unavailable.")

    token = credentials.credentials
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,512}\.[A-Za-z0-9_-]{43}", token):
        raise unauthorized

    payload, signature = token.split(".")
    digest = hmac.digest(secret.encode("ascii"), payload.encode("ascii"), "sha256")
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=")
    if not hmac.compare_digest(expected, signature.encode("ascii")):
        raise unauthorized

    try:
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, RecursionError):
        raise unauthorized from None
    if not isinstance(claims, dict) or claims.get("typ") != "docqa_workspace":
        raise unauthorized
    user_id = claims.get("sub")
    expires_at = claims.get("exp")
    if type(user_id) is not int or user_id <= 0 or type(expires_at) is not int or expires_at <= time.time():
        raise unauthorized
    return user_id
