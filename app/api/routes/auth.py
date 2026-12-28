from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import get_current_user
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/v1")


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


@router.post("/auth/login")
def login(body: dict, service: AuthService = Depends(get_auth_service)) -> dict:
    email = body.get("email") or ""
    password = body.get("password") or ""
    result = service.login(email, password)
    if result is None:
        raise HTTPException(status_code=401, detail="邮箱或密码不正确")
    return result


@router.get("/auth/me")
def me(
    user: dict = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> dict:
    result = service.me(user.get("sub", ""))
    if result is None:
        raise HTTPException(status_code=404, detail="user not found")
    return result