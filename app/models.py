"""Database tables, defined as SQLModel classes.

Design notes worth knowing:
- Shipment.status is the current state; ShipmentEvent is the full history. Both
  are written in one transaction (see services/lifecycle.py), so they can't differ.
- A partner's spare capacity is derived (max_capacity minus active shipments),
  not stored, so there is no counter that can drift out of sync.
"""
import secrets
from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import DateTime, Index
from sqlmodel import SQLModel, Field, Relationship


class ShipmentStatus(str, Enum):
    placed = "placed"
    in_transit = "in_transit"
    out_for_delivery = "out_for_delivery"
    delivered = "delivered"
    cancelled = "cancelled"


class Admin(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    email: str = Field(unique=True, index=True)
    password_hash: str


class Customer(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    email: str = Field(unique=True, index=True)
    password_hash: str
    zip_code: str                               # pickup ZIP


class DeliveryPartner(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    email: str = Field(unique=True, index=True)
    password_hash: str
    max_capacity: int
    serviceable_zips: list["ServiceableLocation"] = Relationship(back_populates="partner")


class ServiceableLocation(SQLModel, table=True):
    # One row per (partner, ZIP) pair: the many-to-many between partners and ZIPs.
    partner_id: int = Field(foreign_key="deliverypartner.id", primary_key=True)
    zip_code: str = Field(primary_key=True, index=True)
    partner: DeliveryPartner = Relationship(back_populates="serviceable_zips")


class Shipment(SQLModel, table=True):
    # allocation counts active shipments per partner, so index exactly that
    __table_args__ = (Index("ix_shipment_partner_status", "partner_id", "status"),)

    id: int | None = Field(default=None, primary_key=True)
    content: str
    weight: float
    destination: str = Field(index=True)        # destination ZIP
    recipient_email: str                        # who receives the parcel and the OTP
    # random code for public tracking, so nobody can walk through ids 1, 2, 3...
    tracking_code: str = Field(
        default_factory=lambda: secrets.token_urlsafe(9), unique=True, index=True)
    status: ShipmentStatus = ShipmentStatus.placed
    customer_id: int = Field(foreign_key="customer.id", index=True)
    partner_id: int | None = Field(default=None, foreign_key="deliverypartner.id")
    timeline: list["ShipmentEvent"] = Relationship(back_populates="shipment")


class ShipmentEvent(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    shipment_id: int = Field(foreign_key="shipment.id", index=True)
    status: ShipmentStatus
    location: str | None = None
    description: str | None = None
    # timezone=True makes this TIMESTAMPTZ; asyncpg rejects aware datetimes otherwise
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_type=DateTime(timezone=True),
    )
    shipment: Shipment = Relationship(back_populates="timeline")
