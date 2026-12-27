import json
import os
import time
from datetime import datetime

import pika

from messaging import connect, declare, TIMETABLE_QUEUE, BINDING_KEY

QUEUE = TIMETABLE_QUEUE
TIMETABLE_FILE = os.getenv("TIMETABLE_FILE", "timetable.json")
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "3"))


class TemporaryError(Exception):
    """Temporary file/storage failure."""


def say(text: str) -> None:
    print(f"{datetime.now():%H:%M:%S} [timetable] {text}", flush=True)


def load_timetable() -> dict:
    if not os.path.exists(TIMETABLE_FILE):
        return {}
    with open(TIMETABLE_FILE, encoding="utf-8") as f:
        return json.load(f)


def save_timetable(data: dict) -> None:
    tmp = TIMETABLE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, TIMETABLE_FILE)


def already_exists(data: dict, message_id: str) -> bool:
    for exams in data.values():
        for exam in exams:
            if exam.get("message_id") == message_id:
                return True
    return False


def retry_or_dead(ch, method, props, body, attempt: int, error: Exception) -> None:
    if attempt >= MAX_ATTEMPTS:
        say(f"{props.message_id[:8]} failed {attempt} times, moved to {QUEUE}.dead")
        ch.basic_nack(method.delivery_tag, requeue=False)
        return

    wait = 0.5 * 2 ** (attempt - 1)
    say(f"{props.message_id[:8]} attempt {attempt} failed ({error}); retry in {wait} s")
    time.sleep(wait)

    retry_props = pika.BasicProperties(
        delivery_mode=2,
        message_id=props.message_id,
        content_type=props.content_type,
        headers={"x-attempt": attempt + 1},
    )
    ch.basic_publish(exchange="", routing_key=QUEUE, body=body, properties=retry_props)
    ch.basic_ack(method.delivery_tag)


def handle(ch, method, props, body) -> None:
    attempt = int((props.headers or {}).get("x-attempt", 1))

    try:
        event = json.loads(body)
        for key in ("message_id", "course_code", "exam_date", "exam_time", "room"):
            event[key]
    except (ValueError, KeyError, TypeError):
        say(f"POISON message, moved to {QUEUE}.dead: {body[:60]!r}")
        ch.basic_nack(method.delivery_tag, requeue=False)
        return

    message_id = event["message_id"]

    try:
        data = load_timetable()
        if already_exists(data, message_id):
            say(f"skip duplicate {message_id[:8]}")
            ch.basic_ack(method.delivery_tag)
            return

        day = event["exam_date"]
        data.setdefault(day, [])
        data[day].append(
            {
                "message_id": message_id,
                "exam_id": event.get("exam_id"),
                "course_code": event["course_code"],
                "exam_date": event["exam_date"],
                "exam_time": event["exam_time"],
                "room": event["room"],
            }
        )
        save_timetable(data)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        retry_or_dead(ch, method, props, body, attempt, error)
        return

    say(f"added {message_id[:8]} {event['course_code']} on {event['exam_date']}")
    ch.basic_ack(method.delivery_tag)


if __name__ == "__main__":
    conn = connect()
    ch = conn.channel()
    declare(ch, QUEUE, BINDING_KEY)
    ch.basic_qos(prefetch_count=1)
    ch.basic_consume(QUEUE, handle)
    say(f"waiting for messages on '{QUEUE}' (Ctrl+C to stop)")
    try:
        ch.start_consuming()
    except KeyboardInterrupt:
        say("stopped")