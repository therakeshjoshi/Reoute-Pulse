"""Public tracking: a one-off read, and a WebSocket that pushes changes live."""
import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app import database
from app.database import get_session
from app.models import Shipment, ShipmentEvent
from app.schemas import TrackingOut
from app.services.events import channel

router = APIRouter(prefix="/track", tags=["tracking"])


async def _find(session: AsyncSession, code: str) -> Shipment | None:
    return await session.scalar(select(Shipment).where(Shipment.tracking_code == code))


@router.get("/{tracking_code}", response_model=TrackingOut)
async def track(tracking_code: str, session: AsyncSession = Depends(get_session)):
    shipment = await _find(session, tracking_code)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    events = (await session.scalars(
        select(ShipmentEvent).where(ShipmentEvent.shipment_id == shipment.id)
        .order_by(ShipmentEvent.id))).all()
    return {"tracking_code": tracking_code, "destination": shipment.destination,
            "status": shipment.status, "timeline": [e.model_dump() for e in events]}


@router.websocket("/{tracking_code}/live")
async def live(ws: WebSocket, tracking_code: str):
    await ws.accept()
    async with database.redis_client.pubsub() as pubsub:
        # subscribe first, then read the current status, so no change slips between
        await pubsub.subscribe(channel(tracking_code))
        # a short session: don't hold a DB connection for as long as the page is open
        async with database.async_session() as session:
            shipment = await _find(session, tracking_code)
        if not shipment:
            await ws.close(code=4404)
            return
        await ws.send_text(json.dumps({"status": shipment.status.value}))

        async def forward():
            async for msg in pubsub.listen():
                if msg["type"] == "message":
                    await ws.send_text(msg["data"])

        task = asyncio.create_task(forward())
        try:
            while True:                    # we only read to notice the client leaving
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
