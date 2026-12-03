from concurrent.futures import ThreadPoolExecutor
import statistics
import time

import httpx

API_URL = "http://127.0.0.1:8000"
RECEIVER_URL = "http://127.0.0.1:9000"
PHASE_SIZE = 100
TOTAL_EVENTS = PHASE_SIZE * 3
CONCURRENCY = 20


def list_all_events_for_endpoint(client: httpx.Client, endpoint_id: str) -> list[dict]:
    events = []
    offset = 0
    while True:
        resp = client.get(
            f"{API_URL}/api/v1/events",
            params={"endpoint_id": endpoint_id, "limit": 200, "offset": offset},
        )
        resp.raise_for_status()
        batch = resp.json()
        events.extend(batch)
        if len(batch) < 200:
            break
        offset += 200
    return events


def main() -> None:
    event_type = f"bench.order.{int(time.time())}"
    limits = httpx.Limits(max_connections=30, max_keepalive_connections=20)

    with httpx.Client(timeout=15.0, limits=limits) as client:
        client.post(f"{RECEIVER_URL}/reset").raise_for_status()

        ep = client.post(
            f"{API_URL}/api/v1/endpoints",
            json={"url": "http://mock_receiver:9000/webhook", "event_types": [event_type]},
        )
        ep.raise_for_status()
        ep_data = ep.json()
        endpoint_id = ep_data["id"]

        client.post(
            f"{RECEIVER_URL}/chaos",
            json={"mode": "ok", "signing_secret": ep_data["signing_secret"]},
        ).raise_for_status()

        print(f"Benchmark started: {TOTAL_EVENTS} events (concurrency={CONCURRENCY}) -> {event_type}")

        def send_one(idx: int) -> tuple[float, list[str]]:
            start = time.perf_counter()
            resp = client.post(
                f"{API_URL}/api/v1/events",
                json={"event_type": event_type, "payload": {"seq": idx, "amount": 100 + idx}},
            )
            resp.raise_for_status()
            return (time.perf_counter() - start) * 1000, resp.json()["event_ids"]

        latencies_ms: list[float] = []
        ingested_ids: list[str] = []

        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
            # Phase 1: Healthy receiver
            for lat, ids in pool.map(send_one, range(0, PHASE_SIZE)):
                latencies_ms.append(lat)
                ingested_ids.extend(ids)

            # Phase 2: Simulated 503 downstream outage
            client.post(f"{RECEIVER_URL}/chaos", json={"mode": "fail_503"}).raise_for_status()
            print("  [CHAOS] Downstream server switched to 503 OUTAGE")
            for lat, ids in pool.map(send_one, range(PHASE_SIZE, PHASE_SIZE * 2)):
                latencies_ms.append(lat)
                ingested_ids.extend(ids)

            # Phase 3: Downstream recovery
            client.post(f"{RECEIVER_URL}/chaos", json={"mode": "ok"}).raise_for_status()
            print("  [CHAOS] Downstream server RECOVERED (200 OK)")
            for lat, ids in pool.map(send_one, range(PHASE_SIZE * 2, TOTAL_EVENTS)):
                latencies_ms.append(lat)
                ingested_ids.extend(ids)

        ingest_elapsed = time.perf_counter() - t0
        print(f"Ingested {len(ingested_ids)} events in {ingest_elapsed:.2f}s. Waiting for retries/deliveries...")

        deadline = time.time() + 160
        delivered = 0
        while time.time() < deadline:
            events = list_all_events_for_endpoint(client, endpoint_id)
            counts = {"PENDING": 0, "RETRYING": 0, "DELIVERED": 0, "DEAD_LETTER": 0}
            for ev in events:
                counts[ev["status"]] += 1

            if counts["DEAD_LETTER"] > 0:
                client.post(
                    f"{API_URL}/api/v1/dlq/replay-bulk",
                    json={"endpoint_id": endpoint_id, "limit": 500},
                )

            delivered = counts["DELIVERED"]
            print(f"  Progress: {counts}")
            if delivered == TOTAL_EVENTS:
                break
            time.sleep(2)

        total_elapsed = time.perf_counter() - t0
        receiver_stats = client.get(f"{RECEIVER_URL}/stats").json()

    sorted_lat = sorted(latencies_ms)
    p50 = statistics.median(sorted_lat)
    p95 = sorted_lat[int(len(sorted_lat) * 0.95) - 1]
    ingest_rate_per_min = (TOTAL_EVENTS / ingest_elapsed) * 60
    end_to_end_rate_per_min = (delivered / total_elapsed) * 60
    dropped = TOTAL_EVENTS - receiver_stats["unique_verified_events"]

    print("\n================ BENCHMARK RECONCILIATION ================")
    print(f"Total Events Ingested:          {len(ingested_ids)}")
    print(f"PostgreSQL DELIVERED Count:     {delivered}")
    print(f"Receiver Unique HMAC-Verified:  {receiver_stats['unique_verified_events']}")
    print(f"Receiver Total HTTP Hits:       {receiver_stats['total_requests']} (includes retries)")
    print(f"Rejected HMAC Signatures:       {receiver_stats['rejected_signatures']}")
    print(f"Dropped Events:                 {dropped}")
    print(f"API Ingestion Latency (p50/p95):{p50:.1f}ms / {p95:.1f}ms")
    print(f"API Ingestion Rate:             {ingest_rate_per_min:,.0f} events/minute")
    print(f"End-to-End Rate (with outage):  {end_to_end_rate_per_min:,.0f} events/minute")
    print("==========================================================")

    assert dropped == 0, f"Expected 0 dropped events, found {dropped}"
    assert receiver_stats["rejected_signatures"] == 0
    print("PASS: 0 dropped events and 100% HMAC-SHA256 verification!")


if __name__ == "__main__":
    main()
