"""Delivery-partner endpoints: account, serviceable ZIPs, assigned shipments."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.database import get_session
from app.deps import current_partner, get_payload
from app.models import DeliveryPartner, ServiceableLocation, Shipment
from app.routers.auth import login_user, logout_token, signup_user
from app.schemas import (
    LocationsIn, LoginData, PartnerSignup, ShipmentOut, StatusUpdate, TokenOut,
)
from app.services.allocation import active_counts
from app.services.lifecycle import change_status, lock_shipment

router = APIRouter(prefix="/partner", tags=["partner"])


@router.post("/signup", response_model=TokenOut)
async def signup(data: PartnerSignup, session: AsyncSession = Depends(get_session)):
    return await signup_user(session, "partner", data)


@router.post("/login", response_model=TokenOut)
async def login(data: LoginData, session: AsyncSession = Depends(get_session)):
    return await login_user(session, "partner", data)


@router.post("/logout", dependencies=[Depends(current_partner)])
async def logout(payload: dict = Depends(get_payload)):
    return await logout_token(payload)


@router.get("/me")
async def me(
    partner: DeliveryPartner = Depends(current_partner),
    session: AsyncSession = Depends(get_session),
):
    load = await active_counts(session, [partner.id])
    return {"id": partner.id, "name": partner.name,
            "active": load.get(partner.id, 0), "max_capacity": partner.max_capacity}


@router.post("/locations")
async def add_locations(
    data: LocationsIn,
    partner: DeliveryPartner = Depends(current_partner),
    session: AsyncSession = Depends(get_session),
):
    existing = set((await session.scalars(
        select(ServiceableLocation.zip_code)
        .where(ServiceableLocation.partner_id == partner.id))).all())
    for z in set(data.zip_codes) - existing:
        session.add(ServiceableLocation(partner_id=partner.id, zip_code=z))
    await session.commit()
    return {"serviceable_zips": sorted(existing | set(data.zip_codes))}


@router.delete("/locations/{zip_code}")
async def remove_location(
    zip_code: str,
    partner: DeliveryPartner = Depends(current_partner),
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(ServiceableLocation, (partner.id, zip_code))
    if not row:
        raise HTTPException(404, "You do not serve this ZIP")
    await session.delete(row)
    await session.commit()
    return {"removed": zip_code}


@router.get("/shipments", response_model=list[ShipmentOut])
async def assigned_shipments(
    limit: int = 50,
    partner: DeliveryPartner = Depends(current_partner),
    session: AsyncSession = Depends(get_session),
):
    return (await session.scalars(
        select(Shipment).where(Shipment.partner_id == partner.id)
        .order_by(Shipment.id.desc()).limit(min(limit, 100)))).all()


@router.patch("/shipments/{shipment_id}")
async def update_status(
    shipment_id: int,
    data: StatusUpdate,
    partner: DeliveryPartner = Depends(current_partner),
    session: AsyncSession = Depends(get_session),
):
    shipment = await lock_shipment(session, shipment_id)
    if not shipment or shipment.partner_id != partner.id:
        raise HTTPException(404, "Shipment not found")
    await change_status(session, shipment, data.status, data.location,
                        data.description, data.verification_code)
    return {"shipment_id": shipment_id, "status": shipment.status}
