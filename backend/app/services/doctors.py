from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta, timezone

from app.db import read_connection
from app.errors import NotFoundError, ValidationError
from app.repositories import queries

IST = timezone(timedelta(hours=5, minutes=30))


def _is_upcoming_slot(slot_date: str, start_time: str) -> bool:
    now = datetime.now(IST)
    today_str = now.date().isoformat()
    if slot_date > today_str:
        return True
    if slot_date < today_str:
        return False
    return start_time > now.strftime("%H:%M")


def _validate_date(slot_date: str | None) -> str:
    if not slot_date:
        return datetime.now(IST).date().isoformat()
    try:
        date.fromisoformat(slot_date)
    except ValueError as exc:
        raise ValidationError("Date must be in YYYY-MM-DD format.") from exc
    return slot_date


def get_filter_options() -> dict:
    today_str = datetime.now(IST).date().isoformat()
    with read_connection() as conn:
        return queries.get_filter_options(conn, min_date=today_str)


def search_doctors(
    *,
    specialization: str | None,
    location: str | None,
    search: str | None,
    slot_date: str | None,
    only_available: bool,
    page: int,
    page_size: int,
) -> dict:
    target_date = _validate_date(slot_date)
    spec = specialization.strip() if specialization and specialization.strip() else None
    loc = location.strip() if location and location.strip() else None
    query_text = search.strip() if search and search.strip() else None

    started = time.perf_counter()
    with read_connection() as conn:
        rows, total = queries.search_doctors(
            conn,
            specialization=spec,
            location=loc,
            search=query_text,
            slot_date=target_date,
            only_available=only_available,
            page=page,
            page_size=page_size,
        )
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)

    total_pages = max(1, math.ceil(total / page_size)) if total else 1
    return {
        "items": [dict(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "date": target_date,
        "query_time_ms": elapsed_ms,
    }


def get_doctor_slots(
    *,
    doctor_id: int,
    slot_date: str | None,
    user_id: int,
) -> dict:
    target_date = _validate_date(slot_date)
    with read_connection() as conn:
        doctor = queries.get_doctor_with_counts(conn, doctor_id=doctor_id, slot_date=target_date)
        if not doctor:
            raise NotFoundError("Doctor not found.")
        slots = queries.get_doctor_slots(
            conn,
            doctor_id=doctor_id,
            slot_date=target_date,
            user_id=user_id,
        )
    visible_slots = [
        row for row in slots if _is_upcoming_slot(row["slot_date"], row["start_time"])
    ]
    return {
        "doctor": dict(doctor),
        "date": target_date,
        "slots": [
            {
                "id": row["id"],
                "doctor_id": row["doctor_id"],
                "slot_date": row["slot_date"],
                "start_time": row["start_time"],
                "end_time": row["end_time"],
                "status": row["status"],
                "version": row["version"],
                "is_mine": bool(row["is_mine"]),
                "my_booking_id": row["my_booking_id"],
            }
            for row in visible_slots
        ],
    }
