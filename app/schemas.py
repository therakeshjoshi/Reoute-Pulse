"""Request and response shapes (Pydantic), kept separate from the DB tables.

These define what the API accepts and returns. FastAPI validates every incoming
body against them automatically, which is why a bad request gets a clear 422
without us writing validation code.
"""
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.models import ShipmentStatus


class CustomerSignup(BaseModel):
    name: str
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    zip_code: str


class PartnerSignup(BaseModel):
    name: str
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    max_capacity: int = Field(gt=0)


class LoginData(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LocationsIn(BaseModel):
    zip_codes: list[str]


class ShipmentCreate(BaseModel):
    content: str
    weight: float = Field(gt=0, le=25)       # business rule: max 25 kg
    destination: str                         # destination ZIP
    recipient_email: EmailStr


class StatusUpdate(BaseModel):
    status: ShipmentStatus
    location: str | None = None
    description: str | None = None
    verification_code: str | None = None     # required only when moving to delivered


class EventOut(BaseModel):
    status: ShipmentStatus
    location: str | None
    description: str | None
    created_at: datetime


class ShipmentOut(BaseModel):
    """What the customer, partner and admin see."""
    id: int
    tracking_code: str
    content: str
    weight: float
    destination: str
    recipient_email: str
    status: ShipmentStatus
    partner_id: int | None


class TrackingOut(BaseModel):
    """What the public sees: no emails, no internal ids."""
    tracking_code: str
    destination: str
    status: ShipmentStatus
    timeline: list[EventOut]


class CapacityIn(BaseModel):
    max_capacity: int = Field(gt=0)
