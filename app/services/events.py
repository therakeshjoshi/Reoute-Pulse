"""Live tracking events over Redis pub/sub.

Every status change is published to a channel named after the tracking code. The
WebSocket endpoint subscribes to that channel. Going through Redis, rather than a
list of sockets in memory, means it still works with several API processes.
"""
import json

from app import database


def channel(tracking_code: str) -> str:
    return f"track:{tracking_code}"


async def publish(tracking_code: str, status: str) -> None:
    await database.redis_client.publish(channel(tracking_code), json.dumps({"status": status}))
