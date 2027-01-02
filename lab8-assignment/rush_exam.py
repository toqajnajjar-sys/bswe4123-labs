import os
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx

EXAM_URLS = os.getenv(
    "EXAM_URLS",
    "http://localhost:9002,http://localhost:9003,http://localhost:9004",
).split(",")

room = sys.argv[1] if len(sys.argv) > 1 else "R1"
hour = sys.argv[2] if len(sys.argv) > 2 else "10"
n = int(sys.argv[3]) if len(sys.argv) > 3 else 20

start_together = threading.Barrier(n)


def one_booking(i: int):
    url = EXAM_URLS[i % len(EXAM_URLS)]
    body = {
        "exam_id": f"EXAM{i:03d}",
        "room": room,
        "hour": hour,
    }

    start_together.wait()
    t0 = time.perf_counter()

    try:
        reply = httpx.post(f"{url}/bookings", json=body, timeout=30)
        return (
            reply.status_code,
            reply.headers.get("X-Served-By", "?"),
            time.perf_counter() - t0,
            reply.text,
        )
    except httpx.HTTPError as error:
        return type(error).__name__, "-", time.perf_counter() - t0, str(error)


t0 = time.perf_counter()
with ThreadPoolExecutor(max_workers=n) as pool:
    results = list(pool.map(one_booking, range(n)))
total = time.perf_counter() - t0

print("answers:   ", dict(Counter(status for status, _, _, _ in results)))
print("served by: ", dict(Counter(copy for _, copy, _, _ in results)))
print(f"slowest:    {max(t for _, _, t, _ in results):.2f} s")
print(f"whole rush: {total:.2f} s")

state = httpx.get(f"{EXAM_URLS[0]}/bookings/{room}/{hour}", timeout=5).json()
print("booking state:", state)