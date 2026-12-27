import asyncio
import hashlib
import json
import os
import re
import time
from datetime import datetime

import httpx
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from observability import request_id, setup
from messaging import publish_exam_scheduled 

ROOM_URL = os.getenv("ROOM_URL", "http://localhost:8003")
ROOM_TIMEOUT = float(os.getenv("ROOM_TIMEOUT", "2.0"))
LOSE_FIRST_REPLY = os.getenv("LOSE_FIRST_REPLY") == "1"

app = FastAPI(title="Exam Scheduler Service")
log = setup(app, "exams")

seen_request_ids = set()
saved_replies = {}
exams_by_id = {}

rooms_api = httpx.Client(base_url=ROOM_URL, timeout=ROOM_TIMEOUT)


@app.middleware("http")
async def lose_first_reply(request: Request, call_next):
    response = await call_next(request)
    rid = request.headers.get("X-Request-ID")
    if (
        LOSE_FIRST_REPLY
        and request.method == "POST"
        and request.url.path == "/exams"
        and rid
        and rid not in seen_request_ids
    ):
        seen_request_ids.add(rid)
        await asyncio.sleep(3)
    return response


def err(status, message, details=None):
    return JSONResponse(
        status_code=status,
        content={"error": {"message": message, "details": details or []}},
    )


def validate(body):
    details = []
    if not isinstance(body, dict):
        return [{"field": "body", "problem": "must be a JSON object"}]

    required = [
        "exam_id",
        "course_code",
        "room_id",
        "date",
        "start_time",
        "duration_min",
    ]
    for f in required:
        if f not in body:
            details.append({"field": f, "problem": "is required"})

    if "exam_id" in body and not re.fullmatch(r"E\d{4}", str(body["exam_id"])):
        details.append({"field": "exam_id", "problem": "must match E0001 style"})

    if "course_code" in body and not re.fullmatch(
        r"[A-Z]{4}\d{4}", str(body["course_code"])
    ):
        details.append(
            {"field": "course_code", "problem": "must match BSWE4321 style"}
        )

    if "room_id" in body and not str(body["room_id"]).strip():
        details.append({"field": "room_id", "problem": "must not be empty"})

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


def fingerprint(body):
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


@app.get("/config")
def config():
    return {
        "room_url": ROOM_URL,
        "room_timeout": ROOM_TIMEOUT,
        "lose_first_reply": LOSE_FIRST_REPLY,
    }


@app.post("/exams", status_code=201)
async def schedule_exam(
    request: Request,
    idempotency_key: str | None = Header(
        default=None, min_length=8, max_length=64
    ),
):
    t0 = time.perf_counter()
    body = await request.json()

    fp = fingerprint(body)

    if idempotency_key and idempotency_key in saved_replies:
        saved = saved_replies[idempotency_key]
        if saved["fingerprint"] != fp:
            return err(
                422,
                "This Idempotency-Key was already used for a different request",
                [
                    {
                        "field": "Idempotency-Key",
                        "problem": "same key with different body",
                    }
                ],
            )

        log.info(
            "idempotent replay",
            extra={
                "fields": {
                    "key": idempotency_key,
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                }
            },
        )
        return JSONResponse(
            status_code=201,
            content=saved["body"],
            headers={"Idempotent-Replayed": "true"},
        )

    details = validate(body)
    if details:
        return err(422, "Validation failed", details)

    try:
        reply = rooms_api.post(
            "/bookings",
            json=body,
            headers={"X-Request-ID": request_id()},
        )
    except httpx.TimeoutException:
        log.warning(
            "room service timed out",
            extra={"fields": {"timeout_s": ROOM_TIMEOUT}},
        )
        return err(504, "The Room Booking Service did not answer in time")
    except httpx.ConnectError:
        log.error("room service unreachable", extra={"fields": {"url": ROOM_URL}})
        return err(503, "The Room Booking Service is unavailable")

    log.info(
        "called room service",
        extra={
            "fields": {
                "status": reply.status_code,
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        },
    )

    if reply.status_code >= 500:
        return err(502, "The Room Booking Service failed to answer correctly")

    if reply.status_code >= 400:
        try:
            content = reply.json()
        except Exception:
            content = {
                "error": {"message": reply.text, "details": []}
            }
        return JSONResponse(status_code=reply.status_code, content=content)

    booking = reply.json()

    exam = {
        "exam_id": body["exam_id"],
        "course_code": body["course_code"],
        "room_id": body["room_id"],
        "date": body["date"],
        "start_time": body["start_time"],
        "duration_min": body["duration_min"],
        "booking": booking,
    }

    exams_by_id[body["exam_id"]] = exam

    try:
        mid = publish_exam_scheduled(
            course_code=body["course_code"],
            exam_date=body["date"],
            exam_time=body["start_time"],
            room=body["room_id"],
            student_ids=body.get("student_ids", ["demo-student"]),
            exam_id=body["exam_id"],
        )
        log.info("exam event published", extra={"fields": {"message_id": mid}})
    except Exception as error:
        log.error(
            "exam event NOT published",
            extra={"fields": {"error": type(error).__name__}},
        )
        
    if idempotency_key:
        saved_replies[idempotency_key] = {
            "fingerprint": fp,
            "body": exam,
        }

    log.info(
        "exam scheduled",
        extra={
            "fields": {
                "exam_id": body["exam_id"],
                "key": idempotency_key,
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        },
    )
    return exam


@app.get("/exams/{exam_id}")
def show_exam(exam_id: str):
    if exam_id not in exams_by_id:
        return err(
            404,
            "Exam booking not found",
            [{"field": "exam_id", "problem": "not found"}],
        )
    return exams_by_id[exam_id]