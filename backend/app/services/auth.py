from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from app.db import read_connection, run_write_transaction
from app.errors import ConflictError, UnauthorizedError
from app.repositories import queries

SESSION_TTL_HOURS = 24 * 7
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    _, n_s, r_s, p_s, salt_hex, expected_hex = parts
    try:
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
        )
    except ValueError:
        return False
    return hmac.compare_digest(derived.hex(), expected_hex)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _create_session(conn: sqlite3.Connection, user_id: int) -> str:
    now = _utc_now()
    queries.delete_expired_sessions(conn, _format_iso(now))
    raw_token = secrets.token_urlsafe(32)
    expires_at = _format_iso(now + timedelta(hours=SESSION_TTL_HOURS))
    queries.insert_session(
        conn,
        token_hash=hash_token(raw_token),
        user_id=user_id,
        expires_at=expires_at,
    )
    return raw_token


def register_user(*, name: str, email: str, phone: str, password: str) -> dict:
    password_hash = hash_password(password)

    def _tx(conn: sqlite3.Connection) -> dict:
        if queries.get_user_by_email(conn, email):
            raise ConflictError("An account with this email already exists.", code="EMAIL_EXISTS")
        try:
            user_id = queries.insert_user(
                conn,
                name=name,
                email=email,
                phone=phone,
                password_hash=password_hash,
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "An account with this email already exists.",
                code="EMAIL_EXISTS",
            ) from exc
        token = _create_session(conn, user_id)
        user_row = queries.get_user_by_id(conn, user_id)
        return {"token": token, "user": dict(user_row)}

    return run_write_transaction(_tx)


def login_user(*, email: str, password: str) -> dict:
    def _tx(conn: sqlite3.Connection) -> dict:
        row = queries.get_user_by_email(conn, email)
        if not row or not verify_password(password, row["password_hash"]):
            raise UnauthorizedError("Invalid email or password.", code="INVALID_CREDENTIALS")
        token = _create_session(conn, int(row["id"]))
        return {
            "token": token,
            "user": {
                "id": row["id"],
                "name": row["name"],
                "email": row["email"],
                "phone": row["phone"],
                "created_at": row["created_at"],
            },
        }

    return run_write_transaction(_tx)


def logout_token(raw_token: str) -> None:
    token_digest = hash_token(raw_token)

    def _tx(conn: sqlite3.Connection) -> None:
        queries.delete_session(conn, token_digest)

    run_write_transaction(_tx)


def get_authenticated_user(raw_token: str) -> dict:
    now_iso = _format_iso(_utc_now())
    token_digest = hash_token(raw_token)
    with read_connection() as conn:
        row = queries.get_session_user(conn, token_hash=token_digest, now_iso=now_iso)
    if not row:
        raise UnauthorizedError("Session expired or invalid. Please sign in again.")
    return dict(row)
