"""Reproduce every performance number quoted for this project.

    python -m bench.run

Needs Postgres and Redis running. It uses its own database (routepulse_bench,
wiped on each run), Redis db 1 and port 8010, so your demo data is untouched.
Results are printed and saved to bench/results.json.

By default emails go to a throwaway SMTP server on this machine, with no added
delay. To time a real provider, set SMTP_* in .env and run:
    python -m bench.run --real-smtp-to you@gmail.com
"""
import argparse
import asyncio
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

from sqlalchemy.engine import make_url

from app.config import settings

BASE = make_url(settings.DATABASE_URL)
BENCH_URL = BASE.set(database="routepulse_bench").render_as_string(hide_password=False)
BENCH_REDIS = settings.REDIS_URL.rsplit("/", 1)[0] + "/1"
PORT, SMTP_PORT = 8010, 8025
API = f"http://127.0.0.1:{PORT}"
os.environ.update(DATABASE_URL=BENCH_URL, REDIS_URL=BENCH_REDIS)
settings.DATABASE_URL, settings.REDIS_URL = BENCH_URL, BENCH_REDIS

import aiohttp                                              # noqa: E402
import asyncpg                                              # noqa: E402
from aiosmtpd.controller import Controller                  # noqa: E402

from app import database                                    # noqa: E402
from app.models import (                                    # noqa: E402
    Customer, DeliveryPartner, ServiceableLocation, Shipment, ShipmentEvent, ShipmentStatus,
)
from app.security import create_token, hash_password        # noqa: E402
from app.services.allocation import find_partner            # noqa: E402

ZONES = [str(400001 + i) for i in range(60)]
PARTNERS, SHIPMENTS = 30, 600
RACE_ZIP, RACE_CAP = "999001", 5


def ms(xs):
    xs = sorted(xs)
    return {"median_ms": round(statistics.median(xs), 2),
            "p95_ms": round(xs[int(len(xs) * .95) - 1], 2), "max_ms": round(xs[-1], 2)}


async def seed():
    conn = await asyncpg.connect(user=BASE.username, password=BASE.password, host=BASE.host,
                                 port=BASE.port or 5432, database="postgres")
    await conn.execute("DROP DATABASE IF EXISTS routepulse_bench WITH (FORCE)")
    await conn.execute("CREATE DATABASE routepulse_bench")
    await conn.close()
    await database.init_db()
    await database.redis_client.flushdb()

    rnd, pw = random.Random(1), await hash_password("bench12345")
    async with database.async_session() as s:
        cust = Customer(name="Bench", email="c@demo.com", password_hash=pw, zip_code="400001")
        ps = [DeliveryPartner(name=f"P{i}", email=f"p{i}@demo.com", password_hash=pw,
                              max_capacity=100_000) for i in range(PARTNERS)]
        race = DeliveryPartner(name="Race", email="race@demo.com", password_hash=pw,
                               max_capacity=RACE_CAP)
        s.add_all([cust, race, *ps])
        await s.flush()
        s.add(ServiceableLocation(partner_id=race.id, zip_code=RACE_ZIP))
        serving = {z: rnd.sample(ps, 5) for z in ZONES}          # 5 partners per zone
        s.add_all(ServiceableLocation(partner_id=p.id, zip_code=z)
                  for z, group in serving.items() for p in group)
        ships = []
        for i in range(SHIPMENTS):
            z = rnd.choice(ZONES)
            ships.append(Shipment(
                content="Box", weight=1, destination=z, recipient_email="r@demo.com",
                status=rnd.choice(list(ShipmentStatus)), customer_id=cust.id,
                partner_id=rnd.choice(serving[z]).id))
        s.add_all(ships)
        await s.flush()
        s.add_all(ShipmentEvent(shipment_id=x.id, status=x.status) for x in ships)
        await s.commit()
        return cust.id, [x.tracking_code for x in ships]


async def bench_allocation(n=500):
    times = []
    for i in range(n + 20):
        async with database.async_session() as s:
            await s.connection()
            t = time.perf_counter()
            partner, _ = await find_partner(s, random.choice(ZONES))
            times.append((time.perf_counter() - t) * 1000)
            assert partner
            await s.rollback()
    return ms(times[20:])                       # first 20 are warm-up


class Server:
    """The real API process, plus a Celery worker when emails are queued."""
    def __init__(self, mode, real_smtp):
        env = {**os.environ, "NOTIFY_MODE": mode}
        if not real_smtp:
            env.update(SMTP_HOST="127.0.0.1", SMTP_PORT=str(SMTP_PORT), SMTP_USER="")
        cmds = [["uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"]]
        if mode == "celery":
            cmds.append(["celery", "-A", "app.worker", "worker", "--pool=solo", "--loglevel=error"])
        self.procs = [subprocess.Popen([sys.executable, "-m", *c], env=env,
                                       stdout=subprocess.DEVNULL) for c in cmds]

    async def __aenter__(self):
        async with aiohttp.ClientSession() as c:
            for _ in range(150):
                try:
                    async with c.get(API + "/health") as r:
                        if r.status == 200:
                            await asyncio.sleep(4)          # let the worker finish starting
                            return self
                except aiohttp.ClientError:
                    pass
                await asyncio.sleep(.2)
        raise RuntimeError("API did not start")

    async def __aexit__(self, *_):
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            try:
                p.wait(15)
            except subprocess.TimeoutExpired:
                p.kill()


def booking(zip_code=None, to="r@demo.com"):
    return {"content": "Box", "weight": 1, "recipient_email": to,
            "destination": zip_code or random.choice(ZONES)}


async def bench_latency(headers, n, to):
    """One request at a time, so this is response time and not queueing."""
    times = []
    async with aiohttp.ClientSession(headers=headers) as c:
        for _ in range(n + 5):
            t = time.perf_counter()
            async with c.post(API + "/customer/shipments", json=booking(to=to)) as r:
                assert r.status == 201, await r.text()
            times.append((time.perf_counter() - t) * 1000)
    return ms(times[5:])


async def bench_load(headers, codes, write_share, seconds=15, clients=50):
    """`clients` users each sending requests back to back."""
    times, errors, stop = [], 0, time.perf_counter() + seconds
    conn = aiohttp.TCPConnector(limit=clients)
    async with aiohttp.ClientSession(connector=conn, headers=headers) as c:
        async def user():
            nonlocal errors
            while time.perf_counter() < stop:
                t = time.perf_counter()
                if random.random() < write_share:
                    req = c.post(API + "/customer/shipments", json=booking())
                else:
                    req = c.get(f"{API}/track/{random.choice(codes)}")
                async with req as r:
                    await r.read()
                    errors += r.status >= 400
                times.append((time.perf_counter() - t) * 1000)
        start = time.perf_counter()
        await asyncio.gather(*[user() for _ in range(clients)])
        took = time.perf_counter() - start
    return {"requests_per_sec": round(len(times) / took), "clients": clients,
            "errors": errors, **ms(times)}


async def bench_race(headers, n=30):
    async with aiohttp.ClientSession(headers=headers) as c:
        async def one():
            async with c.post(API + "/customer/shipments", json=booking(RACE_ZIP)) as r:
                return r.status
        codes = await asyncio.gather(*[one() for _ in range(n)])
    return {"simultaneous": n, "capacity": RACE_CAP, "accepted": codes.count(201)}


async def main(to):
    n = 20 if to else 300
    smtp = None
    if not to:
        class Sink:
            async def handle_DATA(self, server, session, envelope):
                return "250 OK"
        smtp = Controller(Sink(), hostname="127.0.0.1", port=SMTP_PORT)
        smtp.start()
    cust_id, codes = await seed()
    headers = {"Authorization": "Bearer " + create_token(cust_id, "customer")}
    out = {"machine": f"{platform.system()}, {os.cpu_count()} cores, Python {platform.python_version()}",
           "seed": {"zones": len(ZONES), "partners": PARTNERS, "shipments": SHIPMENTS},
           "allocation_query": await bench_allocation()}
    async with Server("sync", to):
        out["booking_latency_sync_email"] = await bench_latency(headers, n, to or "r@demo.com")
    async with Server("celery", to):
        out["booking_latency_celery"] = await bench_latency(headers, n, to or "r@demo.com")
        a, b = (out[k]["median_ms"] for k in ("booking_latency_sync_email", "booking_latency_celery"))
        out["median_latency_reduction_pct"] = round(100 * (1 - b / a))
        out["race"] = await bench_race(headers)
        if not to:                              # never load-test a real mailbox
            out["load_tracking_only"] = await bench_load(headers, codes, 0)
            out["load_90_read_10_book"] = await bench_load(headers, codes, .1)
            out["load_booking_only"] = await bench_load(headers, codes, 1)
    if smtp:
        smtp.stop()
    await database.redis_client.aclose()
    await database.engine.dispose()
    print(json.dumps(out, indent=2))
    Path(__file__).with_name("results.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--real-smtp-to", default="")
    asyncio.run(main(ap.parse_args().real_smtp_to))
