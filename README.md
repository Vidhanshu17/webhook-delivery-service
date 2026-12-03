# Fault-Tolerant Webhook & Async Job Delivery Service

A production-grade asynchronous webhook delivery engine inspired by Stripe, Razorpay, and GitHub webhook infrastructure. Decouples event ingestion from unreliable external HTTP endpoints using FastAPI, PostgreSQL, Redis, and Celery.

## Architecture Flow

Producer -> POST /api/v1/events (202 Accepted) -> FastAPI API -> (1) Persist PENDING in PostgreSQL -> (2) Enqueue event_id to Redis -> Celery Worker Pool -> HMAC-SHA256 Signed POST -> Client Webhook Server

Failed transient attempts (5xx / 429 / timeout) re-enqueue with exponential backoff + equal jitter; Celery Beat runs a 60s outbox sweeper for stale/overdue events; permanent 4xx or exhausted retries route to DEAD_LETTER with single/bulk replay endpoints.

## Key Engineering Features

- **Non-Blocking Ingestion (202 Accepted):** Persists events to PostgreSQL before dispatching to Redis.
- **HMAC-SHA256 Signing & Replay Protection:** Signs timestamp.body with per-endpoint whsec_ secrets (X-Webhook-Signature: t=...,v1=...) verified via constant-time comparison within a 300s window.
- **Exponential Backoff with Equal Jitter:** Retries transient failures with growing delays (5s -> 25s -> 125s, capped at 300s) and honors Retry-After headers.
- **DLQ & Replay API:** Routes permanent 4xx errors and exhausted retries to DEAD_LETTER, with single and bulk replay endpoints.
- **Zero-Drop Outbox Sweeper & Crash Safety:** Uses task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1, and a 60s Celery Beat sweeper.
- **SSRF Protection:** Blocks loopback, private, and cloud metadata IP ranges before outbound dispatch.

## Quickstart (Docker Compose)

Run: docker compose up -d --build

- FastAPI + Swagger Docs: http://localhost:8000/docs
- Flower Worker Monitor: http://localhost:5555
- Chaos Mock Receiver: http://localhost:9000/stats

## Testing & Chaos Benchmark Results

Run: pytest and python scripts/chaos_benchmark.py

| Metric | Verified Result |
| :--- | :--- |
| Automated Test Suite | 26 / 26 passing (unit + integration) |
| API Ingestion Throughput | ~4,455 events/minute (300 concurrent events in 4.04s) |
| Simulated Outage Mode | Mid-stream 503 Service Unavailable + automatic backoff recovery |
| HMAC-SHA256 Verification | 100% (0 rejected signatures) |
| Dropped Events | 0 (reconciled PostgreSQL vs. receiver unique IDs) |
