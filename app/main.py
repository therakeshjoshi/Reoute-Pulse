"""FastAPI application entry point. Run with:
    python -m uvicorn app.main:app --reload
then open http://localhost:8000/ (demo) or http://localhost:8000/docs (API).
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from sqlmodel import select

from app import database
from app.config import settings
from app.models import Admin
from app.routers import admin, customer, partner, tracking
from app.security import hash_password

FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "index.html"


async def ensure_admin():
    async with database.async_session() as session:
        if not await session.scalar(select(Admin).where(Admin.email == settings.ADMIN_EMAIL)):
            session.add(Admin(name="Admin", email=settings.ADMIN_EMAIL,
                              password_hash=await hash_password(settings.ADMIN_PASSWORD)))
            await session.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await database.init_db()
    await ensure_admin()
    yield


app = FastAPI(title="RoutePulse", lifespan=lifespan)
for r in (customer, partner, admin, tracking):
    app.include_router(r.router)


@app.get("/", include_in_schema=False)
def home():
    # served from the same origin as the API, so no CORS is needed
    return FileResponse(FRONTEND)


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}
