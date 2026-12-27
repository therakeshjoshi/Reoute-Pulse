"""Admin endpoints: oversight and manual intervention.

There is no admin signup; the first admin is created from the environment.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.database import get_session
from app.deps import current_admin, get_payload
from app.models import DeliveryPartner, Shipment, ShipmentEvent, ShipmentStatus
from app.routers.auth import login_user, logout_token
from app.schemas import CapacityIn, LoginData, ShipmentOut, TokenOut
from app.services.allocation import active_counts, find_partner
from app.services.lifecycle import lock_shipment

router = APIRouter(prefix="/admin", tags=["admin"])
admin_only = [Depends(current_admin)]


@router.post("/login", response_model=TokenOut)
async def login(data: LoginData, session: AsyncSession = Depends(get_session)):
    return await login_user(session, "admin", data)


@router.post("/logout", dependencies=admin_only)
async def logout(payload: dict = Depends(get_payload)):
    return await logout_token(payload)


@router.get("/stats", dependencies=admin_only)
async def stats(session: AsyncSession = Depends(get_session)):
    rows = dict((await session.execute(
        select(Shipment.status, func.count()).group_by(Shipment.status))).all())
    return {s.value: rows.get(s, 0) for s in ShipmentStatus}


@router.get("/shipments", response_model=list[ShipmentOut], dependencies=admin_only)
async def all_shipments(
    status: ShipmentStatus | None = None,
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Shipment).order_by(Shipment.id.desc()).limit(min(limit, 100))
    if status:
        stmt = stmt.where(Shipment.status == status)
    return (await session.scalars(stmt)).all()


@router.get("/partners", dependencies=admin_only)
async def partners(session: AsyncSession = Depends(get_session)):
    rows = (await session.scalars(select(DeliveryPartner).order_by(DeliveryPartner.id))).all()
    load = await active_counts(session, [p.id for p in rows])
    return [{"id": p.id, "name": p.name, "active": load.get(p.id, 0),
             "max_capacity": p.max_capacity} for p in rows]


@router.patch("/partners/{partner_id}", dependencies=admin_only)
async def set_capacity(
    partner_id: int, data: CapacityIn, session: AsyncSession = Depends(get_session),
):
    partner = await session.get(DeliveryPartner, partner_id, with_for_update=True)
    if not partner:
        raise HTTPException(404, "Partner not found")
    partner.max_capacity = data.max_capacity
    await session.commit()
    return {"id": partner.id, "max_capacity": partner.max_capacity}


@router.post("/shipments/{shipment_id}/reassign", dependencies=admin_only)
async def reassign(shipment_id: int, session: AsyncSession = Depends(get_session)):
    """Move a not-yet-collected shipment to the next least-loaded partner."""
    shipment = await lock_shipment(session, shipment_id)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    if shipment.status != ShipmentStatus.placed:
        raise HTTPException(409, "Only a placed shipment can be reassigned")
    partner, err = await find_partner(session, shipment.destination, shipment.partner_id)
    if err:
        raise HTTPException(422, "No other partner is available for this ZIP")
    shipment.partner_id = partner.id
    session.add(ShipmentEvent(shipment_id=shipment.id, status=shipment.status,
                              description="Reassigned to another partner"))
    await session.commit()
    return {"shipment_id": shipment.id, "partner_id": partner.id}
