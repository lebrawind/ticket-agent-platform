from __future__ import annotations

from fastapi import HTTPException, Request

from app.core.security import verify_token


def get_current_user(request: Request) -> dict:
    """Verify the Bearer token issued by /auth/login and return its payload."""
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="未登录")
    payload = verify_token(authorization.removeprefix("Bearer "))
    if payload is None:
        raise HTTPException(status_code=401, detail="token 无效或已过期")
    return payload


def require_roles(user: dict, roles: set[str]) -> dict:
    if user.get("role") not in roles:
        raise HTTPException(status_code=403, detail="角色权限不足")
    return user