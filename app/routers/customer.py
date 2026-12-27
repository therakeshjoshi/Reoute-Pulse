"""Customer endpoints: account, book a shipment, list and cancel own shipments."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.database import get_session
from app.deps import current_customer, get_payload
from app.models import Customer, Shipment, ShipmentEvent, ShipmentStatus
from app.routers.auth import login_user, logout_token, signup_user
from app.schemas import CustomerSignup, LoginData, ShipmentCreate, ShipmentOut, TokenOut
from app.services.allocation import find_partner
from app.services.lifecycle import change_status, lock_shipment
from app.services.notify import notify
from app.worker import send_status_email

router = APIRouter(prefix="/customer", tags=["customer"])


@router.post("/signup", response_model=TokenOut)
async def signup(data: CustomerSignup, session: AsyncSession = Depends(get_session)):
    return await signup_user(session, "customer", data)


@router.post("/login", response_model=TokenOut)
async def login(data: LoginData, session: AsyncSession = Depends(get_session)):
    return await login_user(session, "customer", data)


@router.post("/logout", dependencies=[Depends(current_customer)])
async def logout(payload: dict = Depends(get_payload)):
    return await logout_token(payload)


@router.get("/me")
async def me(customer: Customer = Depends(current_customer)):
    return {"id": customer.id, "name": customer.name, "zip_code": customer.zip_code}


@router.post("/shipments", response_model=ShipmentOut, status_code=201)
async def create_shipment(
    data: ShipmentCreate,
    customer: Customer = Depends(current_customer),
    session: AsyncSession = Depends(get_session),
):
    partner, err = await find_partner(session, data.destination)
    if err == "no_partner":
        raise HTTPException(422, "No delivery partner serves this ZIP")
    if err == "all_full":
        raise HTTPException(422, "All partners serving this ZIP are at capacity")

    shipment = Shipment(**data.model_dump(), customer_id=customer.id, partner_id=partner.id)
    session.add(shipment)
    await session.flush()                 # gives us shipment.id, still inside the transaction
    session.add(ShipmentEvent(
        shipment_id=shipment.id, status=ShipmentStatus.placed,
        location=customer.zip_code, description="Shipment placed"))
    await session.commit()                # saves both rows and releases the allocation lock

    await notify(send_status_email, shipment.recipient_email, shipment.tracking_code, "placed")
    return shipment


@router.get("/shipments", response_model=list[ShipmentOut])
async def my_shipments(
    limit: int = 50,
    customer: Customer = Depends(current_customer),
    session: AsyncSession = Depends(get_session),
):
    return (await session.scalars(
        select(Shipment).where(Shipment.customer_id == customer.id)
        .order_by(Shipment.id.desc()).limit(min(limit, 100)))).all()


@router.post("/shipments/{shipment_id}/cancel")
async def cancel_shipment(
    shipment_id: int,
    customer: Customer = Depends(current_customer),
    session: AsyncSession = Depends(get_session),
):
    shipment = await lock_shipment(session, shipment_id)
    if not shipment or shipment.customer_id != customer.id:
        raise HTTPException(404, "Shipment not found")
    await change_status(session, shipment, ShipmentStatus.cancelled,
                        description="Cancelled by customer")
    return {"shipment_id": shipment_id, "status": shipment.status}
