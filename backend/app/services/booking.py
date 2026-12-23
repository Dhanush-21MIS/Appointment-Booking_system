from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from app.db import read_connection, run_write_transaction
from app.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from app.repositories import queries

VALID_BOOKING_STATUSES = {"CONFIRMED", "CANCELLED", "RESCHEDULED"}
CLINIC_OPEN_TIME = "10:00"
CLINIC_CLOSE_TIME = "20:00"
IST = timezone(timedelta(hours=5, minutes=30))


def _format_time_12(time_str: str) -> str:
    try:
        hour_s, minute = time_str.split(":", 1)
        hour = int(hour_s)
    except ValueError:
        return time_str
    period = "PM" if hour >= 12 else "AM"
    hour_12 = hour % 12 or 12
    return f"{hour_12}:{minute} {period}"


def _ensure_within_slot_hours(slot) -> None:
    if slot["start_time"] < CLINIC_OPEN_TIME or slot["end_time"] > CLINIC_CLOSE_TIME:
        raise ValidationError(
            "Appointments can only be booked between 10:00 AM and 8:00 PM.",
            code="OUTSIDE_BOOKING_HOURS",
        )


def _ensure_slot_not_past(slot) -> None:
    now = datetime.now(IST)
    today_str = now.date().isoformat()
    if slot["slot_date"] < today_str or (
        slot["slot_date"] == today_str and slot["start_time"] <= now.strftime("%H:%M")
    ):
        raise ValidationError(
            "This slot time has already passed. Please choose an upcoming slot.",
            code="PAST_SLOT",
        )


def book_slot(
    *,
    user_id: int,
    slot_id: int,
    reason: str = "",
    expected_version: int | None = None,
    idempotency_key: str | None = None,
) -> dict:
    """Book an appointment slot with 4-layer double-booking prevention:

    1. BEGIN IMMEDIATE acquires a write lock upfront (no lock-upgrade deadlock).
    2. Idempotency key returns the existing booking on safe client retries.
    3. Conditional UPDATE checks status='AVAILABLE' (and optional version).
    4. Partial UNIQUE INDEX ux_bookings_active_slot enforces uniqueness in SQLite.
    """
    cleaned_key = idempotency_key.strip() if idempotency_key and idempotency_key.strip() else None

    def _tx(conn: sqlite3.Connection) -> dict:
        if cleaned_key:
            existing = queries.get_booking_by_idempotency_key(conn, idempotency_key=cleaned_key)
            if existing:
                if int(existing["user_id"]) != user_id:
                    raise ConflictError(
                        "Idempotency key is already used by another account.",
                        code="IDEMPOTENCY_CONFLICT",
                    )
                return {
                    "booking": dict(existing),
                    "replayed": True,
                    "message": "Returned existing booking for this idempotency key.",
                }

        slot = queries.get_slot_by_id(conn, slot_id)
        if not slot:
            raise NotFoundError("Appointment slot not found.", code="SLOT_NOT_FOUND")

        _ensure_within_slot_hours(slot)
        _ensure_slot_not_past(slot)

        if slot["status"] != "AVAILABLE":
            raise ConflictError(
                "This slot has already been booked. Please pick another time.",
                code="SLOT_ALREADY_BOOKED",
            )

        if expected_version is not None and int(slot["version"]) != expected_version:
            raise ConflictError(
                "This slot was modified concurrently. Please refresh and try again.",
                code="STALE_SLOT_VERSION",
            )

        overlap = queries.find_user_overlapping_booking(
            conn,
            user_id=user_id,
            slot_date=slot["slot_date"],
            start_time=slot["start_time"],
        )
        if overlap:
            raise ConflictError(
                f"You already have a confirmed appointment on {overlap['slot_date']} "
                f"at {_format_time_12(overlap['start_time'])} with {overlap['doctor_name']}.",
                code="USER_TIME_OVERLAP",
            )

        # Atomic conditional state transition AVAILABLE -> BOOKED
        updated = queries.claim_slot_atomic(
            conn,
            slot_id=slot_id,
            expected_version=expected_version,
        )
        if updated != 1:
            raise ConflictError(
                "This slot was just booked by another user. Please choose another slot.",
                code="SLOT_ALREADY_BOOKED",
            )

        try:
            booking_id = queries.insert_booking(
                conn,
                user_id=user_id,
                doctor_id=int(slot["doctor_id"]),
                slot_id=slot_id,
                reason=reason,
                idempotency_key=cleaned_key,
            )
        except sqlite3.IntegrityError as exc:
            # Storage-level partial unique index safety net
            raise ConflictError(
                "Double booking prevented by database constraint.",
                code="SLOT_ALREADY_BOOKED",
            ) from exc

        queries.insert_booking_event(
            conn,
            booking_id=booking_id,
            actor_user_id=user_id,
            event_type="BOOKED",
            slot_id=slot_id,
            note=reason or "Appointment confirmed",
        )

        detail = queries.get_booking_detail(conn, booking_id=booking_id)
        return {
            "booking": dict(detail),
            "replayed": False,
            "message": "Appointment booked successfully.",
        }

    return run_write_transaction(_tx)


def cancel_booking(
    *,
    user_id: int,
    booking_id: int,
    expected_version: int | None = None,
    note: str = "",
) -> dict:
    """Atomically cancel a CONFIRMED booking and release its slot."""

    def _tx(conn: sqlite3.Connection) -> dict:
        booking = queries.get_booking_raw(conn, booking_id=booking_id)
        if not booking:
            raise NotFoundError("Booking not found.", code="BOOKING_NOT_FOUND")
        if int(booking["user_id"]) != user_id:
            raise ForbiddenError("You can only cancel your own appointments.")
        if booking["status"] != "CONFIRMED":
            raise ConflictError(
                f"Cannot cancel a booking that is already {booking['status'].lower()}.",
                code="INVALID_BOOKING_STATE",
            )

        updated = queries.transition_booking_status(
            conn,
            booking_id=booking_id,
            user_id=user_id,
            new_status="CANCELLED",
            expected_version=expected_version,
        )
        if updated != 1:
            raise ConflictError(
                "Booking was modified concurrently. Please refresh and retry.",
                code="STALE_BOOKING_VERSION",
            )

        released = queries.release_slot_atomic(conn, slot_id=int(booking["slot_id"]))
        if released != 1:
            # Roll back entire transaction so bookings & slots never diverge
            raise ConflictError(
                "Slot consistency check failed while releasing slot. Transaction rolled back.",
                code="CONSISTENCY_ERROR",
            )

        queries.insert_booking_event(
            conn,
            booking_id=booking_id,
            actor_user_id=user_id,
            event_type="CANCELLED",
            slot_id=int(booking["slot_id"]),
            note=note.strip() or "Cancelled by patient",
        )

        detail = queries.get_booking_detail(conn, booking_id=booking_id)
        return {
            "booking": dict(detail),
            "replayed": False,
            "message": "Appointment cancelled and slot released.",
        }

    return run_write_transaction(_tx)


def reschedule_booking(
    *,
    user_id: int,
    booking_id: int,
    new_slot_id: int,
    expected_booking_version: int | None = None,
    expected_slot_version: int | None = None,
    reason: str | None = None,
) -> dict:
    """Atomically reschedule a CONFIRMED booking onto a new slot.

    If claiming the new slot fails for any reason, the transaction rolls back
    so the user NEVER loses their original appointment.
    """

    def _tx(conn: sqlite3.Connection) -> dict:
        old_booking = queries.get_booking_raw(conn, booking_id=booking_id)
        if not old_booking:
            raise NotFoundError("Booking not found.", code="BOOKING_NOT_FOUND")
        if int(old_booking["user_id"]) != user_id:
            raise ForbiddenError("You can only reschedule your own appointments.")
        if old_booking["status"] != "CONFIRMED":
            raise ConflictError(
                f"Cannot reschedule a booking that is already {old_booking['status'].lower()}.",
                code="INVALID_BOOKING_STATE",
            )

        old_slot_id = int(old_booking["slot_id"])
        if old_slot_id == new_slot_id:
            raise ValidationError("Please select a different slot to reschedule.")

        new_slot = queries.get_slot_by_id(conn, new_slot_id)
        if not new_slot:
            raise NotFoundError("Target appointment slot not found.", code="SLOT_NOT_FOUND")

        _ensure_within_slot_hours(new_slot)
        _ensure_slot_not_past(new_slot)

        if new_slot["status"] != "AVAILABLE":
            raise ConflictError(
                "The selected new slot is no longer available. Your original booking is unchanged.",
                code="SLOT_ALREADY_BOOKED",
            )

        if expected_slot_version is not None and int(new_slot["version"]) != expected_slot_version:
            raise ConflictError(
                "The target slot was updated concurrently. Please refresh and try again.",
                code="STALE_SLOT_VERSION",
            )

        overlap = queries.find_user_overlapping_booking(
            conn,
            user_id=user_id,
            slot_date=new_slot["slot_date"],
            start_time=new_slot["start_time"],
            exclude_booking_id=booking_id,
        )
        if overlap:
            raise ConflictError(
                f"You already have another confirmed appointment on {overlap['slot_date']} "
                f"at {_format_time_12(overlap['start_time'])} with {overlap['doctor_name']}.",
                code="USER_TIME_OVERLAP",
            )

        # 1. Mark old booking RESCHEDULED with optimistic version check
        booking_updated = queries.transition_booking_status(
            conn,
            booking_id=booking_id,
            user_id=user_id,
            new_status="RESCHEDULED",
            expected_version=expected_booking_version,
        )
        if booking_updated != 1:
            raise ConflictError(
                "Booking was modified concurrently. Please refresh and retry.",
                code="STALE_BOOKING_VERSION",
            )

        # 2. Claim new slot atomically (if this fails, step 1 rolls back cleanly)
        claimed = queries.claim_slot_atomic(
            conn,
            slot_id=new_slot_id,
            expected_version=expected_slot_version,
        )
        if claimed != 1:
            raise ConflictError(
                "The selected new slot was just taken. Your original booking is unchanged.",
                code="SLOT_ALREADY_BOOKED",
            )

        # 3. Release old slot atomically
        released = queries.release_slot_atomic(conn, slot_id=old_slot_id)
        if released != 1:
            raise ConflictError(
                "Slot consistency check failed while releasing old slot. Transaction rolled back.",
                code="CONSISTENCY_ERROR",
            )

        final_reason = reason.strip() if reason is not None else old_booking["reason"]

        try:
            new_booking_id = queries.insert_booking(
                conn,
                user_id=user_id,
                doctor_id=int(new_slot["doctor_id"]),
                slot_id=new_slot_id,
                reason=final_reason,
                idempotency_key=None,
                rescheduled_from_booking_id=booking_id,
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "Double booking prevented during reschedule. Original booking unchanged.",
                code="SLOT_ALREADY_BOOKED",
            ) from exc

        queries.insert_booking_event(
            conn,
            booking_id=booking_id,
            actor_user_id=user_id,
            event_type="RESCHEDULED_OUT",
            slot_id=old_slot_id,
            note=f"Rescheduled to booking #{new_booking_id}",
        )
        queries.insert_booking_event(
            conn,
            booking_id=new_booking_id,
            actor_user_id=user_id,
            event_type="RESCHEDULED_IN",
            slot_id=new_slot_id,
            note=f"Rescheduled from booking #{booking_id}",
        )

        detail = queries.get_booking_detail(conn, booking_id=new_booking_id)
        return {
            "booking": dict(detail),
            "replayed": False,
            "message": "Appointment rescheduled atomically.",
        }

    return run_write_transaction(_tx)


def list_booking_history(*, user_id: int, status: str | None = None) -> list[dict]:
    normalized = status.strip().upper() if status and status.strip() else None
    if normalized and normalized not in VALID_BOOKING_STATUSES:
        raise ValidationError("Status must be CONFIRMED, CANCELLED, or RESCHEDULED.")
    with read_connection() as conn:
        rows = queries.list_user_bookings(conn, user_id=user_id, status=normalized)
    return [dict(row) for row in rows]


def get_booking_events(*, user_id: int, booking_id: int) -> list[dict]:
    with read_connection() as conn:
        booking = queries.get_booking_raw(conn, booking_id=booking_id)
        if not booking:
            raise NotFoundError("Booking not found.", code="BOOKING_NOT_FOUND")
        if int(booking["user_id"]) != user_id:
            raise ForbiddenError("You can only view audit history for your own appointments.")
        rows = queries.list_booking_events(conn, booking_id=booking_id)
    return [dict(row) for row in rows]
