"""Changing a shipment's status, atomically.

The shipment row is locked, the transition is checked, and the new status and its
history event are committed together. If a partner marks a shipment delivered at
the same moment the customer cancels it, one wins and the other gets a 409.

Side effects (live update, email) happen only after the commit, so nobody is told
about a change that was rolled back.
"""
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Shipment, ShipmentEvent, ShipmentStatus
from app.services.events import publish
from app.services.notify import notify
from app.services.otp import generate_otp, verify_otp
from app.services.state_machine import can_transition
from app.worker import send_otp_email, send_status_email


async def lock_shipment(session: AsyncSession, shipment_id: int) -> Shipment | None:
    return await session.get(Shipment, shipment_id, with_for_update=True)


async def change_status(
    session: AsyncSession,
    shipment: Shipment,                 # must come from lock_shipment
    new: ShipmentStatus,
    location: str | None = None,
    description: str | None = None,
    otp: str | None = None,
) -> None:
    if not can_transition(shipment.status, new):
        raise HTTPException(409, f"Cannot move from {shipment.status.value} to {new.value}")

    if new == ShipmentStatus.delivered:
        if not otp:
            raise HTTPException(400, "verification_code is required to mark delivered")
        ok, reason = await verify_otp(shipment.id, otp)
        if not ok:
            raise HTTPException(400, f"OTP check failed: {reason}")

    shipment.status = new
    session.add(ShipmentEvent(
        shipment_id=shipment.id, status=new, location=location, description=description))
    await session.commit()

    await publish(shipment.tracking_code, new.value)
    if new == ShipmentStatus.out_for_delivery:
        code = await generate_otp(shipment.id)
        await notify(send_otp_email, shipment.recipient_email, shipment.tracking_code, code)
    else:
        await notify(send_status_email, shipment.recipient_email, shipment.tracking_code, new.value)
