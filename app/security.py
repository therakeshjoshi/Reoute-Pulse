"""Password hashing and JWT creation/verification.

Passwords are never stored in plain text, only as bcrypt hashes. A JWT carries
the user id (sub), their role, and a unique token id (jti) used for logout.
"""
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi.concurrency import run_in_threadpool
from passlib.context import CryptContext

from app.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# bcrypt is slow on purpose, so run it in a thread or it would freeze the event loop
async def hash_password(plain: str) -> str:
    return await run_in_threadpool(pwd_context.hash, plain)


async def verify_password(plain: str, hashed: str) -> bool:
    return await run_in_threadpool(pwd_context.verify, plain, hashed)


def create_token(user_id: int, role: str) -> str:
    payload = {
        "sub": str(user_id),
        "role": role,
        "jti": uuid.uuid4().hex,     # unique per token, so we can blacklist it on logout
        "exp": datetime.now(timezone.utc) + timedelta(minutes=settings.TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
