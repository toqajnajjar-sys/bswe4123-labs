"""Lab 5 Assignment - exams: safe command-line client for the Exams Office.

Commands:
    python exams.py rooms
    python exams.py schedule E0001 BSWE4321 R101 2026-01-10 09:00 90
    python exams.py show E0001
    python exams.py schedule-batch exams.csv
"""

import argparse
import csv
import hashlib
import json
import os
import sys
import time
import uuid
from datetime import datetime
from urllib.parse import urlsplit

import httpx

ROOM_URL = os.getenv("EXAM_ROOM_URL", "http://localhost:8003")
SCHED_URL = os.getenv("EXAM_SCHED_URL", "http://localhost:8002")
TIMEOUT = float(os.getenv("EXAM_TIMEOUT", "2.0"))
RETRIES = int(os.getenv("EXAM_RETRIES", "3"))
LOG_FILE = os.getenv("EXAM_LOG_FILE", "client.log")


def log(level, message, rid, **fields):
    entry = {
        "time": datetime.now().isoformat(timespec="milliseconds"),
        "level": level,
        "service": "client",
        "request_id": rid,
        "message": message,
        **fields,
    }
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def call(method, url, body=None, key=None, force_retry=False):
    rid = uuid.uuid4().hex[:12]
    headers = {"X-Request-ID": rid}
    if key:
        headers["Idempotency-Key"] = key

    safe = method in ("GET", "PUT", "DELETE") or key is not None or force_retry
    attempts = RETRIES if safe else 1
    path = urlsplit(url).path

    start = time.perf_counter()

    for attempt in range(1, attempts + 1):
        try:
            reply = httpx.request(
                method,
                url,
                json=body,
                headers=headers,
                timeout=TIMEOUT,
            )

            if reply.status_code < 500:
                log(
                    "INFO",
                    "request",
                    rid,
                    method=method,
                    path=path,
                    status=reply.status_code,
                    attempts=attempt,
                    replayed=reply.headers.get("Idempotent-Replayed") == "true",
                    duration_ms=round((time.perf_counter() - start) * 1000, 1),
                )
                return reply, rid

            reason = f"status {reply.status_code}"

        except httpx.TimeoutException:
            reason = "timeout"
        except httpx.ConnectError:
            reason = "cannot connect"

        log(
            "WARNING",
            "attempt failed",
            rid,
            attempt=attempt,
            reason=reason,
        )

        if attempt < attempts:
            time.sleep(0.5 * 2 ** (attempt - 1))

    log(
        "ERROR",
        "operation failed",
        rid,
        method=method,
        path=path,
        attempts=attempts,
        duration_ms=round((time.perf_counter() - start) * 1000, 1),
    )
    return None, rid


def show(reply, rid, ok_text):
    if reply is None:
        print(
            f"? no answer: the outcome is UNKNOWN. "
            f"Check before trying again. [request {rid}]"
        )
        return False

    if reply.status_code < 300:
        again = (
            " (answer replayed: it was already done)"
            if reply.headers.get("Idempotent-Replayed")
            else ""
        )
        print(f"OK {reply.status_code} {ok_text}{again} [request {rid}]")
        return True

    try:
        error = reply.json().get("error", {})
    except Exception:
        error = {"message": reply.text, "details": []}

    print(f"X {reply.status_code} {error.get('message', reply.text)} [request {rid}]")
    for d in error.get("details", []):
        print(f"    {d.get('field')}: {d.get('problem')}")
    return False


def cmd_rooms(args):
    reply, rid = call("GET", f"{ROOM_URL}/rooms")
    if show(reply, rid, "rooms:"):
        for r in reply.json():
            print(
                f"    {r['room_id']:<6} {r['name']:<20} "
                f"capacity {r['capacity']}"
            )
    return True


def cmd_schedule(args):
    key = None if args.no_key else (args.key or uuid.uuid4().hex)
    body = {
        "exam_id": args.exam_id,
        "course_code": args.course_code,
        "room_id": args.room_id,
        "date": args.date,
        "start_time": args.start_time,
        "duration_min": args.duration_min,
    }
    reply, rid = call(
        "POST",
        f"{SCHED_URL}/exams",
        body,
        key=key,
        force_retry=args.force_retry,
    )
    return show(reply, rid, f"exam {args.exam_id} scheduled")


def cmd_show(args):
    reply, rid = call("GET", f"{SCHED_URL}/exams/{args.exam_id}")
    if show(reply, rid, f"booking of {args.exam_id}:"):
        data = reply.json()
        b = data["booking"]
        print(
            f"    course {data['course_code']} room {b['room_id']} "
            f"{b['date']} {b['start_time']} {b['duration_min']} min "
            f"booking {b['booking_id']}"
        )
    return True


def cmd_schedule_batch(args):
    rows = []
    with open(args.file, newline="", encoding="utf-8") as f:
        for row in csv.reader(f):
            if not row:
                continue
            first = row[0].strip()
            if first.startswith("#"):
                continue
            if first.lower() == "exam_id":
                continue
            rows.append([c.strip() for c in row])

    results = {"new": 0, "replayed": 0, "rejected": 0, "unknown": 0}
    start = time.perf_counter()

    try:
        for n, row in enumerate(rows, 1):
            if len(row) < 6:
                results["rejected"] += 1
                print(f"{n:>3}/{len(rows)} bad row -> rejected", flush=True)
                continue

            exam_id, course_code, room_id, date, start_time, duration = row[:6]

            try:
                duration_min = int(duration)
            except ValueError:
                results["rejected"] += 1
                print(f"{n:>3}/{len(rows)} {exam_id} bad duration -> rejected", flush=True)
                continue

            body = {
                "exam_id": exam_id,
                "course_code": course_code,
                "room_id": room_id,
                "date": date,
                "start_time": start_time,
                "duration_min": duration_min,
            }

            key = None
            if not args.no_key:
                key = hashlib.sha256(exam_id.encode()).hexdigest()[:32]

            reply, rid = call("POST", f"{SCHED_URL}/exams", body, key=key)

            if reply is None:
                results["unknown"] += 1
                status = "UNKNOWN"
            elif reply.headers.get("Idempotent-Replayed") == "true":
                results["replayed"] += 1
                status = f"{reply.status_code} replayed"
            elif reply.status_code < 300:
                results["new"] += 1
                status = str(reply.status_code)
            else:
                results["rejected"] += 1
                status = str(reply.status_code)
                try:
                    error = reply.json().get("error", {})
                    for d in error.get("details", []):
                        print(
                            f"    {d.get('field')}: {d.get('problem')}",
                            flush=True,
                        )
                except Exception:
                    pass

            print(
                f"{n:>3}/{len(rows)} {exam_id} {course_code} {room_id} -> {status} "
                f"[request {rid}]",
                flush=True,
            )

    except KeyboardInterrupt:
        print("\nInterrupted by user. Partial summary:")

    elapsed = time.perf_counter() - start
    print(
        f"\nSUMMARY new={results['new']} replayed={results['replayed']} "
        f"rejected={results['rejected']} unknown={results['unknown']} "
        f"in {elapsed:.1f} s"
    )
    return results["unknown"] == 0


def main():
    parser = argparse.ArgumentParser(prog="exams")
    sub = parser.add_subparsers(required=True)

    p = sub.add_parser("rooms", help="list rooms")
    p.set_defaults(func=cmd_rooms)

    p = sub.add_parser("schedule", help="schedule one exam")
    p.add_argument("exam_id")
    p.add_argument("course_code")
    p.add_argument("room_id")
    p.add_argument("date")
    p.add_argument("start_time")
    p.add_argument("duration_min", type=int)
    p.add_argument("--no-key", action="store_true")
    p.add_argument("--key")
    p.add_argument("--force-retry", action="store_true")
    p.set_defaults(func=cmd_schedule)

    p = sub.add_parser("show", help="show one exam booking")
    p.add_argument("exam_id")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser(
        "schedule-batch",
        help="schedule every exam in a CSV file",
    )
    p.add_argument("file")
    p.add_argument("--no-key", action="store_true")
    p.set_defaults(func=cmd_schedule_batch)

    args = parser.parse_args()
    ok = args.func(args)
    sys.exit(0 if ok in (None, True) else 1)


if __name__ == "__main__":
    main()