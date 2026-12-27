"""Delivery OTP, stored in Redis.

When a shipment goes out for delivery, we generate a 6-digit code, store a HASH
of it in Redis under otp:<shipment_id> with a TTL, and (via Celery) send the
plain code to the customer. To mark the shipment delivered, the partner submits
the code; we hash the input and compare. The code is single-use (deleted on
success), time-limited (TTL), and attempt-limited (a counter), which is what
makes it a real verification step rather than a guessable number.

The hash is stored, not the raw code, so that anyone reading Redis cannot see
valid codes.
"""
import hashlib
import secrets

from app.config import settings
from app import database


def _key(shipment_id: int) -> str:
    return f"otp:{shipment_id}"


def _attempts_key(shipment_id: int) -> str:
    return f"otp_attempts:{shipment_id}"


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def generate_otp(shipment_id: int) -> str:
    """Create a fresh 6-digit code, store its hash with a TTL, return the plain code."""
    code = f"{secrets.randbelow(1_000_000):06d}"   # 000000-999999, cryptographically random
    await database.redis_client.set(_key(shipment_id), _hash(code), ex=settings.OTP_TTL_SECONDS)
    await database.redis_client.delete(_attempts_key(shipment_id))
    return code


async def verify_otp(shipment_id: int, code: str) -> tuple[bool, str]:
    """Check a submitted code. Returns (ok, reason)."""
    stored = await database.redis_client.get(_key(shipment_id))
    if stored is None:
        return False, "no code set or code expired"

    # too many wrong tries -> kill the code
    attempts = await database.redis_client.incr(_attempts_key(shipment_id))
    if attempts > settings.OTP_MAX_ATTEMPTS:
        await database.redis_client.delete(_key(shipment_id))
        return False, "too many attempts, code invalidated"

    if _hash(code) != stored:
        return False, "incorrect code"

    # success: single-use, so remove it
    await database.redis_client.delete(_key(shipment_id))
    await database.redis_client.delete(_attempts_key(shipment_id))
    return True, "ok"
