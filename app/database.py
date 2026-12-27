"""Database and Redis connections.

The engine is async (asyncpg under the hood) so that a request waiting on the
database hands the event loop to other requests instead of blocking it. Every
query in the app is awaited through an AsyncSession handed out by get_session.
"""
import redis.asyncio as aioredis
from sqlmodel import SQLModel
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.config import settings

engine = create_async_engine(settings.DATABASE_URL, echo=False, pool_size=20, max_overflow=20)

async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

# One Redis client for the whole app. decode_responses means we get str back, not bytes.
redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)


async def init_db():
    """Create any tables that don't exist yet. Runs once on startup."""
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


async def get_session():
    """Dependency: hand each request its own session and close it afterwards."""
    async with async_session() as session:
        yield session
