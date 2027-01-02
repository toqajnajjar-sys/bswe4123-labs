import logging
import os
import socket
import time

import redis
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from redis_lock import RedisLock, LockNotAcquired

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("exam_service")

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
BOOKING_MODE = os.getenv("BOOKING_MODE", "race").lower()
LOCK_TTL_MS = int(os.getenv("LOCK_TTL_MS", "5000"))
WORK_DELAY = float(os.getenv("WORK_DELAY", "0.2"))

r = redis.Redis.from_url(REDIS_URL, decode_responses=True)
app = FastAPI()


class BookingRequest(BaseModel):
    exam_id: str
    room: str
    hour: str


def booking_key(room: str, hour: str) -> str:
    return f"booking:{room}:{hour}"


@app.middleware("http")
async def add_served_by_header(request, call_next):
    response = await call_next(request)
    response.headers["X-Served-By"] = socket.gethostname()
    return response


def take_booking_unsafe(exam_id: str, room: str, hour: str) -> None:
    key = booking_key(room, hour)

    
    if r.exists(key):
        raise HTTPException(409, "Room and hour already booked")

    
    time.sleep(WORK_DELAY)

    
    r.set(key, exam_id)
    r.sadd(f"exam:{exam_id}:bookings", f"{room}:{hour}")


ATOMIC_BOOK = """
if redis.call('exists', KEYS[1]) == 1 then
    return 0
end
redis.call('set', KEYS[1], ARGV[1])
return 1
"""


@app.post("/bookings", status_code=201)
def book(req: BookingRequest):
    key = booking_key(req.room, req.hour)

    if BOOKING_MODE == "atomic":
        ok = r.eval(ATOMIC_BOOK, 1, key, req.exam_id) == 1
        if not ok:
            raise HTTPException(409, "Room and hour already booked")
        r.sadd(f"exam:{req.exam_id}:bookings", f"{req.room}:{req.hour}")
        return {"status": "booked", "mode": "atomic", "key": key}

    if BOOKING_MODE == "lock":
        lock = RedisLock(
            r,
            f"booking:{req.room}:{req.hour}",
            ttl_ms=LOCK_TTL_MS,
        )
        try:
            with lock:
                take_booking_unsafe(req.exam_id, req.room, req.hour)
        except LockNotAcquired:
            raise HTTPException(503, "Room is busy, try again")
        finally:
            if lock.released_in_time is False:
                log.warning(
                    "lock expired before release",
                    extra={"fields": {"key": lock.key, "ttl_ms": LOCK_TTL_MS}},
                )
        return {"status": "booked", "mode": "lock", "key": key}

    # race mode: no protection
    take_booking_unsafe(req.exam_id, req.room, req.hour)
    return {"status": "booked", "mode": "race", "key": key}


@app.get("/bookings/{room}/{hour}")
def get_booking(room: str, hour: str):
    key = booking_key(room, hour)
    exam_id = r.get(key)
    return {
        "key": key,
        "booked": exam_id is not None,
        "exam_id": exam_id,
    }


@app.get("/health/ready")
def health_ready():
    r.ping()
    return {"ok": True}


@app.get("/config")
def config():
    return {
        "mode": BOOKING_MODE,
        "lock_ttl_ms": LOCK_TTL_MS,
        "work_delay": WORK_DELAY,
        "hostname": socket.gethostname(),
    }