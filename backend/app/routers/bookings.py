from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.deps import get_current_user
from app.schemas import (
    BookingActionResponse,
    BookingEventOut,
    BookingOut,
    CancelBookingRequest,
    CreateBookingRequest,
    RescheduleBookingRequest,
)
from app.services import booking as booking_service

router = APIRouter(prefix="/api/bookings", tags=["bookings"])


@router.get("", response_model=list[BookingOut])
def booking_history(
    status_filter: str | None = Query(default=None, alias="status"),
    user: dict = Depends(get_current_user),
) -> list[dict]:
    return booking_service.list_booking_history(
        user_id=int(user["id"]),
        status=status_filter,
    )


@router.post("", response_model=BookingActionResponse, status_code=status.HTTP_201_CREATED)
def create_booking(
    payload: CreateBookingRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict = Depends(get_current_user),
) -> dict:
    result = booking_service.book_slot(
        user_id=int(user["id"]),
        slot_id=payload.slot_id,
        reason=payload.reason,
        expected_version=payload.expected_version,
        idempotency_key=idempotency_key or payload.idempotency_key,
    )
    if result["replayed"]:
        response.status_code = status.HTTP_200_OK
    return result


@router.post("/{booking_id}/cancel", response_model=BookingActionResponse)
def cancel(
    booking_id: int,
    payload: CancelBookingRequest,
    user: dict = Depends(get_current_user),
) -> dict:
    return booking_service.cancel_booking(
        user_id=int(user["id"]),
        booking_id=booking_id,
        expected_version=payload.expected_version,
        note=payload.note,
    )


@router.post("/{booking_id}/reschedule", response_model=BookingActionResponse)
def reschedule(
    booking_id: int,
    payload: RescheduleBookingRequest,
    user: dict = Depends(get_current_user),
) -> dict:
    return booking_service.reschedule_booking(
        user_id=int(user["id"]),
        booking_id=booking_id,
        new_slot_id=payload.new_slot_id,
        expected_booking_version=payload.expected_booking_version,
        expected_slot_version=payload.expected_slot_version,
        reason=payload.reason,
    )


@router.get("/{booking_id}/events", response_model=list[BookingEventOut])
def booking_events(
    booking_id: int,
    user: dict = Depends(get_current_user),
) -> list[dict]:
    return booking_service.get_booking_events(
        user_id=int(user["id"]),
        booking_id=booking_id,
    )
