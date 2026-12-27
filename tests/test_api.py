"""API tests on in-memory SQLite and a fake Redis, so they need no services.

SQLite ignores row locks, so locking is checked separately against real Postgres
by bench/run.py.
"""
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel import SQLModel

from app import database
from app.config import settings
from app.main import app, ensure_admin
from app.worker import send_otp_email, send_status_email


class FakeRedis:
    def __init__(self):
        self.data, self.published = {}, []

    async def set(self, k, v, ex=None):
        self.data[k] = str(v)

    async def get(self, k):
        return self.data.get(k)

    async def delete(self, *ks):
        for k in ks:
            self.data.pop(k, None)

    async def incr(self, k):
        self.data[k] = str(int(self.data.get(k, "0")) + 1)
        return int(self.data[k])

    async def publish(self, ch, msg):
        self.published.append((ch, msg))


@pytest_asyncio.fixture
async def client(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    redis = FakeRedis()
    monkeypatch.setattr(database, "async_session", session)
    monkeypatch.setattr(database, "redis_client", redis)
    otps = []
    monkeypatch.setattr(send_otp_email, "delay", lambda to, track, code: otps.append(code))
    monkeypatch.setattr(send_status_email, "delay", lambda *a: None)
    await ensure_admin()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.otps, c.redis = otps, redis
        yield c
    await engine.dispose()


def auth(r):
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


async def customer(c, email="c@demo.com"):
    return auth(await c.post("/customer/signup", json={
        "name": "Cust", "email": email, "password": "pw123456", "zip_code": "400001"}))


async def partner(c, email="p@demo.com", cap=5, zips=("400076",)):
    h = auth(await c.post("/partner/signup", json={
        "name": email, "email": email, "password": "pw123456", "max_capacity": cap}))
    await c.post("/partner/locations", headers=h, json={"zip_codes": list(zips)})
    return h


async def admin(c):
    return auth(await c.post("/admin/login", json={
        "email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD}))


async def book(c, h, dest="400076"):
    return await c.post("/customer/shipments", headers=h, json={
        "content": "Books", "weight": 2, "destination": dest, "recipient_email": "r@demo.com"})


async def move(c, h, sid, status, **extra):
    return await c.patch(f"/partner/shipments/{sid}", headers=h, json={"status": status, **extra})


async def test_duplicate_signup(client):
    await customer(client)
    r = await client.post("/customer/signup", json={
        "name": "x", "email": "c@demo.com", "password": "pw123456", "zip_code": "1"})
    assert r.status_code == 400


async def test_each_role_is_kept_out_of_the_others(client):
    tokens = {"customer": await customer(client), "partner": await partner(client),
              "admin": await admin(client)}
    urls = {"customer": "/customer/me", "partner": "/partner/me", "admin": "/admin/stats"}
    for role, h in tokens.items():
        for owner, url in urls.items():
            expected = 200 if owner == role else 403
            assert (await client.get(url, headers=h)).status_code == expected


async def test_logout_revokes_token(client):
    h = await customer(client)
    await client.post("/customer/logout", headers=h)
    assert (await client.get("/customer/me", headers=h)).status_code == 401


async def test_allocation_no_partner_then_full(client):
    h = await customer(client)
    await partner(client, cap=1)
    assert (await book(client, h, "999999")).status_code == 422
    assert (await book(client, h)).status_code == 201
    r = await book(client, h)
    assert r.status_code == 422 and "capacity" in r.json()["detail"]


async def test_allocation_balances_by_utilisation(client):
    h = await customer(client)
    await partner(client, "small@demo.com", cap=2)
    await partner(client, "big@demo.com", cap=4)
    got = [(await book(client, h)).json()["partner_id"] for _ in range(6)]
    assert got.count(1) == 2 and got.count(2) == 4
    assert set(got[:2]) == {1, 2}          # spread out, not filling the first one up


async def test_full_delivery_with_otp(client):
    h, p = await customer(client), await partner(client)
    s = (await book(client, h)).json()
    assert (await move(client, p, s["id"], "delivered")).status_code == 409
    await move(client, p, s["id"], "in_transit")
    await move(client, p, s["id"], "out_for_delivery")
    code = client.otps[-1]
    wrong = "000000" if code != "000000" else "111111"
    assert (await move(client, p, s["id"], "delivered")).status_code == 400
    assert (await move(client, p, s["id"], "delivered", verification_code=wrong)).status_code == 400
    assert (await move(client, p, s["id"], "delivered", verification_code=code)).status_code == 200

    t = (await client.get(f"/track/{s['tracking_code']}")).json()
    assert [e["status"] for e in t["timeline"]] == [
        "placed", "in_transit", "out_for_delivery", "delivered"]
    assert "r@demo.com" not in str(t)      # public page must not leak the email
    assert len(client.redis.published) == 3


async def test_otp_dies_after_three_wrong_tries(client):
    h, p = await customer(client), await partner(client)
    sid = (await book(client, h)).json()["id"]
    await move(client, p, sid, "in_transit")
    await move(client, p, sid, "out_for_delivery")
    code = client.otps[-1]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(3):
        await move(client, p, sid, "delivered", verification_code=wrong)
    assert (await move(client, p, sid, "delivered", verification_code=code)).status_code == 400


async def test_cancel_frees_capacity_and_is_owner_only(client):
    h, other = await customer(client), await customer(client, "c2@demo.com")
    await partner(client, cap=1)
    sid = (await book(client, h)).json()["id"]
    assert (await client.post(f"/customer/shipments/{sid}/cancel", headers=other)).status_code == 404
    assert (await client.post(f"/customer/shipments/{sid}/cancel", headers=h)).status_code == 200
    assert (await book(client, h)).status_code == 201


async def test_admin_can_reassign(client):
    h, a = await customer(client), await admin(client)
    await partner(client, "p1@demo.com")
    await partner(client, "p2@demo.com")
    s = (await book(client, h)).json()
    r = await client.post(f"/admin/shipments/{s['id']}/reassign", headers=a)
    assert r.status_code == 200 and r.json()["partner_id"] != s["partner_id"]


def test_endpoint_count():
    ops = [m for p in app.openapi()["paths"].values() for m in p]
    assert len(ops) >= 15
