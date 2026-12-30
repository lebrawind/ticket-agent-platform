from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time

import jwt

from app.core.config import settings

logger = logging.getLogger(__name__)

ALGORITHM = "HS256"
_EPHEMERAL_SECRET = secrets.token_urlsafe(48)
_warned = False


def _secret() -> str:
    """Signing key: AUTH_SECRET if configured, otherwise a random per-process key."""
    global _warned
    if settings.auth_secret:
        return settings.auth_secret
    if not _warned:
        logger.warning("[auth] AUTH_SECRET 未配置，使用进程内随机密钥：重启后已签发的 token 全部失效")
        _warned = True
    return _EPHEMERAL_SECRET


def hash_password(password: str, salt_hex: str | None = None) -> str:
    salt = salt_hex or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 100_000)
    return f"pbkdf2${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, _ = stored.split("$")
    except ValueError:
        return False
    expected = hash_password(password, salt)
    return hmac.compare_digest(expected, stored)


def create_token(payload: dict) -> str:
    """Issue a standard JWT (HS256) carrying sub/role plus iat/exp."""
    now = int(time.time())
    body = {**payload, "iat": now, "exp": now + settings.token_ttl_seconds}
    return jwt.encode(body, _secret(), algorithm=ALGORITHM)


def verify_token(token: str) -> dict | None:
    """Return the claims, or None if the signature, algorithm or expiry check fails."""
    try:
        return jwt.decode(
            token,
            _secret(),
            algorithms=[ALGORITHM],  # pinned: rejects alg=none and algorithm confusion
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError:
        return None
