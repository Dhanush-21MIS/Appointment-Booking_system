from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.deps import get_current_user
from app.schemas import DoctorSearchOut, DoctorSlotsOut, FilterOptionsOut
from app.services import doctors as doctors_service

router = APIRouter(prefix="/api/doctors", tags=["doctors"])


@router.get("/filters", response_model=FilterOptionsOut)
def get_filters() -> dict:
    return doctors_service.get_filter_options()


@router.get("", response_model=DoctorSearchOut)
def list_doctors(
    specialization: str | None = Query(default=None),
    location: str | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    date: str | None = Query(default=None, alias="date"),
    only_available: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=50),
) -> dict:
    return doctors_service.search_doctors(
        specialization=specialization,
        location=location,
        search=search,
        slot_date=date,
        only_available=only_available,
        page=page,
        page_size=page_size,
    )


@router.get("/{doctor_id}/slots", response_model=DoctorSlotsOut)
def doctor_slots(
    doctor_id: int,
    date: str | None = Query(default=None, alias="date"),
    user: dict = Depends(get_current_user),
) -> dict:
    return doctors_service.get_doctor_slots(
        doctor_id=doctor_id,
        slot_date=date,
        user_id=int(user["id"]),
    )
