# 🚚 RoutePulse

A real-time shipment tracking and dispatch system built with FastAPI, PostgreSQL, Redis and Celery.

Customers book shipments, RoutePulse assigns each one to the least-loaded delivery partner serving that ZIP code, and anyone with the tracking code can follow it live. Deliveries are confirmed with a one-time code.

**Stack:** FastAPI · PostgreSQL · Redis · Celery · WebSockets · Pytest

## Features

### Live tracking

Anyone with a tracking code can follow a shipment. Status changes are pushed to the browser over WebSockets, using Redis pub/sub, so the page never needs a refresh.

<img src="docs/tracking.png" alt="Live tracking timeline from placed to delivered" width="460">

### Smart dispatch

Each booking goes to the least-loaded partner serving the destination ZIP code, so work spreads in proportion to capacity. Row-level locking prevents overbooking when requests arrive together.

<img src="docs/dispatch.png" alt="Admin view of each partner's load against capacity" width="760">

### Shipment booking

Customers book a shipment and immediately get an assigned partner and a tracking code.

<img src="docs/booking.png" alt="Booking a shipment" width="760">

### OTP-verified delivery

A shipment can only be marked delivered with the recipient's 6-digit code. The code is stored hashed in Redis and expires after 5 minutes or 3 wrong attempts.

<img src="docs/otp.png" alt="Delivery rejected because the code is wrong" width="460">

### Role-based access

Customers, delivery partners and admins each have their own accounts and permissions, enforced with JWT. A token for one role is rejected by the others' endpoints.

<img src="docs/roles.png" alt="Separate delivery partner and customer accounts" width="760">

### Admin overview

Admins can see shipment totals and partner load, change a partner's capacity, and reassign shipments.

<img src="docs/admin.png" alt="Shipment totals by status" width="760">

### Background email

Celery sends delivery codes and status updates, with automatic retries, so booking requests don't wait for the mail server.

### REST API

24 endpoints with interactive documentation.

<img src="docs/api.png" alt="Interactive API documentation" width="760">

## Architecture

```mermaid
flowchart LR
    B[Browser] -->|REST| A[FastAPI]
    A -->|WebSocket| B
    A --> P[(PostgreSQL)]
    A -->|OTPs, pub/sub, job queue| R[(Redis)]
    R --> C[Celery worker]
    C --> E[Email]
```

A shipment moves through `placed → in_transit → out_for_delivery → delivered`, and can be cancelled at any point before delivery.

## Requirements

- Python 3.11+
- PostgreSQL
- Redis (on Windows, use [Memurai](https://www.memurai.com/))

## Getting started

**1. Install**

```bash
git clone https://github.com/therakeshjoshi/routepulse.git
cd routepulse
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

**2. Configure**

Create a PostgreSQL database called `routepulse`. Then copy `.env.example` to `.env` and fill in your database login, a long random `SECRET_KEY`, and an admin email and password.

Email is optional. If `SMTP_HOST` is empty, emails and OTPs are printed in the Celery terminal.

**3. Run** (in two terminals)

```bash
python -m uvicorn app.main:app --reload
```

```bash
python -m celery -A app.worker worker --loglevel=info --pool=solo
```

**4. Open** the address that Uvicorn prints. Add `/docs` to it for the interactive API documentation.

## Main endpoints

| Role | Endpoint | Purpose |
|---|---|---|
| Customer | `POST /customer/shipments` | Book a shipment |
| Customer | `POST /customer/shipments/{id}/cancel` | Cancel a shipment |
| Partner | `POST /partner/locations` | Add ZIP codes served |
| Partner | `PATCH /partner/shipments/{id}` | Update status, or deliver with the OTP |
| Admin | `GET /admin/partners` | See each partner's load |
| Admin | `POST /admin/shipments/{id}/reassign` | Move a shipment to another partner |
| Public | `GET /track/{code}` | Get status and history |
| Public | `WS /track/{code}/live` | Receive live updates |

The full list is in the API docs.

## Tests and benchmarks

```bash
python -m pytest        # needs no database or Redis
python -m bench.run     # needs PostgreSQL and Redis; uses its own database
```

Results on a 2-core Linux machine, with every service running locally:

| Measurement | Result |
|---|---|
| Throughput, 50 clients, 90% tracking and 10% booking | 420+ requests/sec |
| Throughput, 50 clients, booking only | ~145 requests/sec |
| Median time to choose a partner (60 zones, 600 shipments) | 1.6 ms |
| 30 simultaneous bookings for 5 free slots | exactly 5 accepted |
| Median booking latency with Celery vs sending email in the request | ~20% lower |

The email comparison used a local mail server, so the gap should be larger with a real provider.

## Project structure

```
app/
  routers/      API endpoints for each role, and tracking
  services/     dispatch, status changes, OTP, live events
  models.py     database tables
  deps.py       authentication and role checks
  worker.py     Celery tasks
bench/          benchmarks
frontend/       web interface
docs/           screenshots
tests/          automated tests
```

## Design decisions

- **Row locks for dispatch.** Without them, two bookings could both see the last free slot and take it. The second one now waits, recounts, and sees that the partner is full.
- **Status and history are saved together.** They share one transaction, so they can't disagree.
- **Redis pub/sub for live updates.** Updates still reach every browser when several API processes are running.
- **Random tracking codes.** Public links can't be guessed by counting through shipment IDs, and they never show email addresses.

## Known limitations

- Tables are created at startup, with no database migrations yet.
- If Redis fails right after a status change is saved, that email or live update is lost. An outbox table would fix this.
- A worker crash can occasionally cause a duplicate email.
