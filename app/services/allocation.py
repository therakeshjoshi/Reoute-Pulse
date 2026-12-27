"""Shipment allocation: pick a delivery partner for a destination ZIP.

1. Find partners serving the ZIP (indexed lookup) and lock their rows.
2. Count each one's active shipments in a single grouped query.
3. Of those with space, choose the least loaded: lowest active / max_capacity.

Why the lock: two requests could both see "1 slot free" and both take it. With
FOR UPDATE the second waits for the first to commit, then counts again and sees
the partner is full. Rows are locked in id order so two requests can't deadlock
by locking the same partners in opposite orders.
"""
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.models import DeliveryPartner, ServiceableLocation, Shipment, ShipmentStatus

ACTIVE = [ShipmentStatus.placed, ShipmentStatus.in_transit, ShipmentStatus.out_for_delivery]


async def active_counts(session: AsyncSession, partner_ids: list[int]) -> dict[int, int]:
    rows = await session.execute(
        select(Shipment.partner_id, func.count())
        .where(Shipment.partner_id.in_(partner_ids), Shipment.status.in_(ACTIVE))
        .group_by(Shipment.partner_id)
    )
    return dict(rows.all())


async def find_partner(session: AsyncSession, zip_code: str, exclude_id: int | None = None):
    """Return (partner, None), or (None, "no_partner" | "all_full").

    The caller must commit or roll back to release the locks.
    """
    stmt = (
        select(DeliveryPartner)
        .join(ServiceableLocation, ServiceableLocation.partner_id == DeliveryPartner.id)
        .where(ServiceableLocation.zip_code == zip_code)
        .order_by(DeliveryPartner.id)
        .with_for_update(of=DeliveryPartner)
    )
    if exclude_id is not None:
        stmt = stmt.where(DeliveryPartner.id != exclude_id)
    partners = (await session.scalars(stmt)).all()
    if not partners:
        return None, "no_partner"

    load = await active_counts(session, [p.id for p in partners])
    free = [p for p in partners if load.get(p.id, 0) < p.max_capacity]
    if not free:
        return None, "all_full"
    return min(free, key=lambda p: load.get(p.id, 0) / p.max_capacity), None
