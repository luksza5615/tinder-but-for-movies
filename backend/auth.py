"""Verify Supabase access tokens and return the approved account's user ID."""
from functools import lru_cache
import os

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)


def allowed_user_ids() -> set[str]:
    return {entry.strip() for entry in os.getenv("SUPABASE_ALLOWED_USER_IDS", "").split(",") if entry.strip()}


@lru_cache(maxsize=1)
def signing_keys(issuer: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{issuer}/.well-known/jwks.json", timeout=5)


def require_member(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    unauthorized = HTTPException(401, "Please sign in with Google.", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    project_url = os.getenv("EXPO_PUBLIC_SUPABASE_URL", "").strip().rstrip("/")
    if not project_url.startswith("https://"):
        raise HTTPException(503, "Supabase authentication is not configured.")
    issuer = f"{project_url}/auth/v1"
    token = credentials.credentials
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") not in ("ES256", "RS256") or not isinstance(header.get("kid"), str):
            raise unauthorized
        key = signing_keys(issuer).get_signing_key(header["kid"])
        claims = jwt.decode(token, key, algorithms=["ES256", "RS256"], audience="authenticated",
                            issuer=issuer, options={"require": ["exp", "sub", "iat", "role"]})
    except jwt.PyJWKClientConnectionError as exc:
        raise HTTPException(503, "Sign-in verification is temporarily unavailable.") from exc
    except jwt.PyJWTError as exc:
        raise unauthorized from exc

    metadata = claims.get("app_metadata")
    methods = claims.get("amr") or []
    if not isinstance(metadata, dict) or metadata.get("provider") != "google":
        raise unauthorized
    # Older tokens omit the provider in AMR. Only trust that fallback for
    # accounts whose project-managed identity metadata names Google alone.
    google_only = metadata.get("providers") == ["google"]
    google_oauth = isinstance(methods, list) and any(
        isinstance(entry, dict) and entry.get("method") == "oauth"
        and (entry.get("provider") == "google" or ("provider" not in entry and google_only))
        for entry in methods)
    if claims["role"] != "authenticated" or claims.get("is_anonymous") is True or not google_oauth:
        raise unauthorized
    if claims["sub"] not in allowed_user_ids():
        raise HTTPException(403, "This account does not have access to Frame. Contact the owner.")
    return claims["sub"]
