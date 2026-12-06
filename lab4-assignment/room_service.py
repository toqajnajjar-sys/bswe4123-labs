import os
import random
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from observability import setup

app = FastAPI(title="Room Booking Service")
FAIL_RATE = float(os.getenv("ROOM_FAIL_RATE", "0.3"))  # Lab 4 - 0.3

# قاعات بسيطة في الذاكرة: كل يوم، القاعة -> قائمة الفواصل الزمنية المحجوزة
rooms = {f"R{i}": [] for i in range(1, 6)}  # 5 قاعات
bookings: dict[str, tuple[str, str, int, int]] = {}  # exam_id -> (room, day, start, end)


@app.middleware("http")
async def random_failure(request: Request, call_next):
    if random.random() < FAIL_RATE:
        raise RuntimeError("simulated failure in the Room Booking Service")
    return await call_next(request)

log = setup(app, "rooms")


class BookingRequest(BaseModel):
    exam_id: str = Field(pattern=r"^EXAM-\d{4}$")
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_hour: int = Field(ge=8, le=20)
    end_hour: int = Field(ge=9, le=21)
    students: int = Field(ge=1, le=500)


@app.post("/bookings", status_code=201)
def book(req: BookingRequest):
    if req.end_hour <= req.start_hour:
        raise HTTPException(422, "end_hour must be after start_hour")
    for room, slots in rooms.items():
        if all(not (req.start_hour < e and req.end_hour > s) for s, e in slots):
            slots.append((req.start_hour, req.end_hour))
            bookings[req.exam_id] = (room, req.day, req.start_hour, req.end_hour)
            log.info("room booked", extra={"fields": {"exam_id": req.exam_id, "room": room}})
            return {"exam_id": req.exam_id, "room": room}
    raise HTTPException(409, "No room is free at that time")