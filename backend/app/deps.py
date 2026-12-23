from __future__ import annotations

from fastapi import Header

from app.errors import UnauthorizedError
from app.services import auth as auth_service


def extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise UnauthorizedError("Missing Authorization header.")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise UnauthorizedError("Authorization header must use Bearer token format.")
    return parts[1].strip()


def get_current_user(authorization: str | None = Header(default=None)) -> dict:
    token = extract_bearer_token(authorization)
    return auth_service.get_authenticated_user(token)


def get_bearer_token(authorization: str | None = Header(default=None)) -> str:
    return extract_bearer_token(authorization)
