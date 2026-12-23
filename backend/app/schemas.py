from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=5, max_length=120)
    phone: str = Field(default="", max_length=20)
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        return v.strip()

    @field_validator("email")
    @classmethod
    def clean_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        return cleaned

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, v: str) -> str:
        return v.strip()


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def clean_email(cls, v: str) -> str:
        return v.strip().lower()


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    phone: str
    created_at: str


class AuthResponse(BaseModel):
    token: str
    user: UserOut


class FilterOptionsOut(BaseModel):
    specializations: list[str]
    locations: list[str]
    dates: list[str]
    total_doctors: int
    total_slots: int
    available_slots: int


class DoctorOut(BaseModel):
    id: int
    name: str
    specialization: str
    location: str
    available_slots: int
    total_slots: int


class DoctorSearchOut(BaseModel):
    items: list[DoctorOut]
    total: int
    page: int
    page_size: int
    total_pages: int
    date: str
    query_time_ms: float


class SlotOut(BaseModel):
    id: int
    doctor_id: int
    slot_date: str
    start_time: str
    end_time: str
    status: Literal["AVAILABLE", "BOOKED"]
    version: int
    is_mine: bool = False
    my_booking_id: int | None = None


class DoctorSlotsOut(BaseModel):
    doctor: DoctorOut
    date: str
    slots: list[SlotOut]


class CreateBookingRequest(BaseModel):
    slot_id: int = Field(..., gt=0)
    reason: str = Field(default="", max_length=250)
    expected_version: int | None = Field(default=None, ge=0)
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=120)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, v: str) -> str:
        return v.strip()


class CancelBookingRequest(BaseModel):
    expected_version: int | None = Field(default=None, ge=0)
    note: str = Field(default="", max_length=250)


class RescheduleBookingRequest(BaseModel):
    new_slot_id: int = Field(..., gt=0)
    expected_booking_version: int | None = Field(default=None, ge=0)
    expected_slot_version: int | None = Field(default=None, ge=0)
    reason: str | None = Field(default=None, max_length=250)


class BookingOut(BaseModel):
    id: int
    user_id: int
    doctor_id: int
    doctor_name: str
    specialization: str
    location: str
    slot_id: int
    slot_date: str
    start_time: str
    end_time: str
    status: Literal["CONFIRMED", "CANCELLED", "RESCHEDULED"]
    reason: str
    version: int
    rescheduled_from_booking_id: int | None = None
    created_at: str
    updated_at: str


class BookingActionResponse(BaseModel):
    booking: BookingOut
    replayed: bool = False
    message: str


class BookingEventOut(BaseModel):
    id: int
    booking_id: int
    actor_user_id: int
    event_type: str
    slot_id: int
    slot_date: str
    start_time: str
    end_time: str
    note: str
    created_at: str
