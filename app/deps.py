"""Role-based access control.

require_role("partner") builds a guard that decodes the token, rejects it if it
was logged out, checks the role claim, and loads that user. A valid token with
the wrong role gets 403; a bad token gets 401.
"""
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app import database
from app.database import get_session
from app.models import Admin, Customer, DeliveryPartner
from app.security import decode_token

bearer = HTTPBearer()

ROLES = {"admin": Admin, "partner": DeliveryPartner, "customer": Customer}


async def get_payload(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    try:
        payload = decode_token(creds.credentials)
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Token expired")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token")
    if await database.redis_client.get(f"blacklist:{payload['jti']}"):
        raise HTTPException(401, "Token has been revoked")
    return payload


def require_role(role: str):
    async def guard(
        payload: dict = Depends(get_payload),
        session: AsyncSession = Depends(get_session),
    ):
        if payload["role"] != role:
            raise HTTPException(403, f"Requires the {role} role")
        user = await session.get(ROLES[role], int(payload["sub"]))
        if not user:
            raise HTTPException(401, "Account not found")
        return user
    return guard


current_admin = require_role("admin")
current_partner = require_role("partner")
current_customer = require_role("customer")
