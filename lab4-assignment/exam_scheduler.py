import os
import time
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, field_validator
from datetime import date

from observability import request_id, setup

ROOM_URL = os.getenv("ROOM_URL", "http://localhost:8003")
TIMEOUT = float(os.getenv("ROOM_TIMEOUT", "1.0"))
MAX_RETRIES = int(os.getenv("ROOM_MAX_RETRIES", "3"))

app = FastAPI(title="Exam Scheduler Service")
log = setup(app, "scheduler")
rooms_api = httpx.Client(base_url=ROOM_URL, timeout=TIMEOUT)

exams: dict[str, dict] = {}


class ExamRequest(BaseModel):
    exam_id: str = Field(pattern=r"^EXAM-\d{4}$", examples=["EXAM-0001"])
    course_code: str = Field(pattern=r"^[A-Z]{4}\d{4}$", examples=["BSWE4321"])
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_hour: int = Field(ge=8, le=20)
    end_hour: int = Field(ge=9, le=21)
    students: int = Field(ge=1, le=500)

    @field_validator("day")
    @classmethod
    def day_not_past(cls, v: str) -> str:
        try:
            d = date.fromisoformat(v)
        except ValueError:
            raise ValueError("day must be YYYY-MM-DD")
        if d < date.today():
            raise ValueError("day must not be in the past")
        return v

    @field_validator("end_hour")
    @classmethod
    def end_after_start(cls, v: int, info):
        start = info.data.get("start_hour")
        if start is not None and v <= start:
            raise ValueError("end_hour must be after start_hour")
        return v


def call_rooms(exam: ExamRequest) -> dict:
    """Call Room Booking with the same request id on every retry."""
    rid = request_id()
    last_reason = ""
    for attempt in range(1, MAX_RETRIES + 1):
        start = time.perf_counter()
        try:
            reply = rooms_api.post("/bookings", headers={"X-Request-ID": rid}, json=exam.model_dump())
        except httpx.TimeoutException:
            last_reason = "timeout"
            log.warning("room service timeout", extra={"fields": {"attempt": attempt, "reason": last_reason}})
        except httpx.ConnectError:
            last_reason = "unreachable"
            log.error("room service unreachable", extra={"fields": {"attempt": attempt, "reason": last_reason}})
            raise HTTPException(503, "The Room Booking Service is unavailable")
        else:
            dur = round((time.perf_counter() - start) * 1000, 1)
            log.info("called room service", extra={"fields": {"attempt": attempt, "status": reply.status_code, "duration_ms": dur}})
            if reply.status_code == 201:
                return reply.json()
            if reply.status_code == 409:
                # definite answer, no retry
                raise HTTPException(409, "No room is free at that time")
            if 500 <= reply.status_code < 600:
                last_reason = f"http_{reply.status_code}"
                log.warning("room service error", extra={"fields": {"attempt": attempt, "reason": last_reason}})
            else:
                raise HTTPException(502, f"Room Booking Service answered {reply.status_code}")
        if attempt < MAX_RETRIES:
            time.sleep(0.2 * attempt)  # backoff
            log.info("retrying", extra={"fields": {"attempt": attempt + 1, "reason": last_reason}})
    raise HTTPException(502, f"Room Booking Service failed after {MAX_RETRIES} retries: {last_reason}")


@app.post("/exams", status_code=201)
def schedule(exam: ExamRequest):
    if exam.exam_id in exams:
        raise HTTPException(409, f"Exam {exam.exam_id} already scheduled")
    booking = call_rooms(exam)
    exams[exam.exam_id] = {**exam.model_dump(), "room": booking["room"]}
    log.info("exam scheduled", extra={"fields": {"exam_id": exam.exam_id, "room": booking["room"]}})
    return exams[exam.exam_id]