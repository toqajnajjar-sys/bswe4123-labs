import os
import re
import time
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from observability import setup

app = FastAPI(title="Room Booking Service")
log = setup(app, "rooms")

ROOMS = [
    {"room_id": "R101", "name": "Room 101", "capacity": 30},
    {"room_id": "R102", "name": "Room 102", "capacity": 50},
    {"room_id": "R201", "name": "Room 201", "capacity": 20},
    {"room_id": "LAB1", "name": "Lab 1", "capacity": 25},
    {"room_id": "HALL", "name": "Main Hall", "capacity": 100},
]

ROOM_IDS = {r["room_id"] for r in ROOMS}
bookings_by_exam = {}
room_slots = {}


def err(status, message, details=None):
    return JSONResponse(
        status_code=status,
        content={"error": {"message": message, "details": details or []}},
    )


def parse_hm(value):
    h, m = map(int, value.split(":"))
    return h * 60 + m


def validate(body):
    details = []
    if not isinstance(body, dict):
        return [{"field": "body", "problem": "must be a JSON object"}]

    required = ["exam_id", "room_id", "date", "start_time", "duration_min"]
    for f in required:
        if f not in body:
            details.append({"field": f, "problem": "is required"})

    if "exam_id" in body and not re.fullmatch(r"E\d{4}", str(body["exam_id"])):
        details.append({"field": "exam_id", "problem": "must match E0001 style"})

    if "room_id" in body and body["room_id"] not in ROOM_IDS:
        details.append({"field": "room_id", "problem": "unknown room"})

    if "date" in body:
        try:
            datetime.strptime(body["date"], "%Y-%m-%d")
        except Exception:
            details.append({"field": "date", "problem": "must be YYYY-MM-DD"})

    if "start_time" in body and not re.fullmatch(
        r"([01]\d|2[0-3]):[0-5]\d", str(body["start_time"])
    ):
        details.append({"field": "start_time", "problem": "must be HH:MM"})

    if "duration_min" in body:
        d = body["duration_min"]
        if not isinstance(d, int) or not (30 <= d <= 240):
            details.append(
                {"field": "duration_min", "problem": "must be integer 30..240"}
            )

    return details


@app.get("/rooms")
def rooms():
    return ROOMS


@app.get("/bookings")
def list_bookings():
    return list(bookings_by_exam.values())


@app.post("/bookings", status_code=201)
async def book(request: Request):
    t0 = time.perf_counter()
    body = await request.json()

    details = validate(body)
    if details:
        return err(422, "Validation failed", details)

    exam_id = body["exam_id"]
    room_id = body["room_id"]
    date = body["date"]
    start_time = body["start_time"]
    duration_min = body["duration_min"]

    if exam_id in bookings_by_exam:
        return err(
            409,
            "Exam already has a booking",
            [{"field": "exam_id", "problem": "already booked"}],
        )

    start = parse_hm(start_time)
    end = start + duration_min

    for (rid, d, t), other_exam in room_slots.items():
        if rid == room_id and d == date:
            other = bookings_by_exam[other_exam]
            other_start = parse_hm(t)
            other_end = other_start + other["duration_min"]
            if start < other_end and other_start < end:
                return err(
                    409,
                    "Room is already booked",
                    [{"field": "room_id", "problem": f"overlaps {other_exam}"}],
                )

    booking = {
        "booking_id": f"B{len(bookings_by_exam) + 1:04d}",
        "exam_id": exam_id,
        "room_id": room_id,
        "date": date,
        "start_time": start_time,
        "duration_min": duration_min,
    }

    bookings_by_exam[exam_id] = booking
    room_slots[(room_id, date, start_time)] = exam_id

    log.info(
        "room booked",
        extra={
            "fields": {
                **booking,
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        },
    )
    return booking


@app.get("/bookings/{exam_id}")
def get_booking(exam_id: str):
    if exam_id not in bookings_by_exam:
        return err(
            404,
            "Booking not found",
            [{"field": "exam_id", "problem": "not found"}],
        )
    return bookings_by_exam[exam_id]