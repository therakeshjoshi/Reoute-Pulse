"""Login and logout work the same for every role, so they are written once here."""
import time

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app import database
from app.deps import ROLES
from app.schemas import LoginData, TokenOut
from app.security import create_token, hash_password, verify_password


async def signup_user(session: AsyncSession, role: str, data) -> TokenOut:
    model = ROLES[role]
    if await session.scalar(select(model).where(model.email == data.email)):
        raise HTTPException(400, "Email already registered")
    fields = data.model_dump(exclude={"password"})
    user = model(**fields, password_hash=await hash_password(data.password))
    session.add(user)
    await session.commit()
    return TokenOut(access_token=create_token(user.id, role))


async def login_user(session: AsyncSession, role: str, data: LoginData) -> TokenOut:
    model = ROLES[role]
    user = await session.scalar(select(model).where(model.email == data.email))
    if not user or not await verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Invalid credentials")
    return TokenOut(access_token=create_token(user.id, role))


async def logout_token(payload: dict) -> dict:
    # block this token until the moment it would have expired anyway
    ttl = max(1, int(payload["exp"] - time.time()))
    await database.redis_client.set(f"blacklist:{payload['jti']}", "1", ex=ttl)
    return {"detail": "logged out"}
