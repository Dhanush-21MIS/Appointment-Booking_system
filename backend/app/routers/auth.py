from __future__ import annotations

from fastapi import APIRouter, Depends, status

from app.deps import get_bearer_token, get_current_user
from app.schemas import AuthResponse, LoginRequest, RegisterRequest, UserOut
from app.services import auth as auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest) -> dict:
    return auth_service.register_user(
        name=payload.name,
        email=payload.email,
        phone=payload.phone,
        password=payload.password,
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest) -> dict:
    return auth_service.login_user(email=payload.email, password=payload.password)


@router.post("/logout")
def logout(token: str = Depends(get_bearer_token)) -> dict:
    auth_service.logout_token(token)
    return {"message": "Signed out successfully."}


@router.get("/me", response_model=UserOut)
def me(user: dict = Depends(get_current_user)) -> dict:
    return user
