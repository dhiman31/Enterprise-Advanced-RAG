"""Small authentication helpers: PBKDF2 password hashes and signed JWTs."""

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.database import get_user_by_id

# Load this backend's .env before reading authentication configuration. This
# module is imported by main.py before app.llm, so relying on llm.py to load the
# file would be too late for JWT settings. Existing process environment values
# take precedence over values in .env.
BACKEND_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=BACKEND_ROOT / ".env", override=False)

JWT_ALGORITHM = "HS256"
TOKEN_MINUTES = 60 * 12
JWT_SECRET_MIN_LENGTH = 32
security = HTTPBearer(auto_error=False)

# Keep this list aligned with the access roles represented in large_v1. Admin
# is a privileged tenant-wide role; the remaining roles are document access
# roles and are intentionally distinct from tenant identity.
ROLES = {
    "admin",
    "employee",
    "engineering",
    "finance",
    "hr",
    "operations",
    "quality",
    "security",
}


def get_jwt_secret() -> str:
    """Return a configured JWT signing secret or fail closed."""
    secret = os.getenv("JWT_SECRET_KEY", "").strip()
    if len(secret.encode("utf-8")) < JWT_SECRET_MIN_LENGTH:
        raise RuntimeError(
            "JWT_SECRET_KEY must be set in backend/.env and contain at least "
            f"{JWT_SECRET_MIN_LENGTH} characters. Generate one with "
            "python -c \"import secrets; print(secrets.token_urlsafe(48))\"."
        )
    return secret


def validate_jwt_configuration() -> None:
    """Validate authentication configuration during application startup."""
    get_jwt_secret()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"pbkdf2_sha256$310000${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = stored.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def create_access_token(user: dict) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user["id"],
        "tenant_id": user["tenant_id"],
        "role": user["role"],
        "iat": now,
        "exp": now + timedelta(minutes=TOKEN_MINUTES),
        "jti": str(uuid4()),
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(security)) -> dict:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        payload = jwt.decode(
            credentials.credentials,
            get_jwt_secret(),
            algorithms=[JWT_ALGORITHM],
        )
        user_id = payload.get("sub")
        tenant_id = payload.get("tenant_id")
        role = payload.get("role")
        if not user_id or not tenant_id or not isinstance(role, str) or role not in ROLES:
            raise unauthorized
    except jwt.PyJWTError:
        raise unauthorized

    user = get_user_by_id(user_id)
    if not user or not user["is_active"]:
        raise unauthorized
    # Database is authoritative: a stale token cannot retain an old role/tenant.
    if user["tenant_id"] != tenant_id or user["role"] != role:
        raise unauthorized
    return user


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Tenant administrator access required.")
    return user
