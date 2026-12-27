import json
import os
import random
import time
from datetime import datetime

import pika

from messaging import connect, declare, NOTIFY_QUEUE, BINDING_KEY

QUEUE = NOTIFY_QUEUE
WORKER = os.getenv("WORKER", f"worker-{os.getpid()}")
DELAY = float(os.getenv("NOTIFY_DELAY", "0.1"))
FAIL_RATE = float(os.getenv("NOTIFY_FAIL_RATE", "0"))
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "3"))

OUTBOX = os.getenv("OUTBOX", "outbox_exam.log")
SENT_IDS = os.getenv("SENT_IDS", "sent_ids_notifier.txt")


class TemporaryError(Exception):
    """Temporary failure: retry may succeed."""


def say(text: str) -> None:
    print(f"{datetime.now():%H:%M:%S} [{WORKER}] {text}", flush=True)


def load_seen_ids() -> set[str]:
    if not os.path.exists(SENT_IDS):
        return set()
    with open(SENT_IDS, encoding="utf-8") as f:
        return {line.strip() for line in f if line.strip()}


def is_seen(message_id: str) -> bool:
    return message_id in load_seen_ids()


def mark_seen(message_id: str) -> None:
    with open(SENT_IDS, "a", encoding="utf-8") as f:
        f.write(message_id + "\n")
        f.flush()
        os.fsync(f.fileno())


def send_emails(event: dict) -> None:
    time.sleep(DELAY)
    if random.random() < FAIL_RATE:
        raise TemporaryError("mail server not answering")

    students = event.get("student_ids") or ["unknown"]
    with open(OUTBOX, "a", encoding="utf-8") as f:
        for student in students:
            f.write(
                f"{datetime.now():%H:%M:%S} {WORKER} {event['message_id']} "
                f"to {student}: exam {event['course_code']} on "
                f"{event['exam_date']} {event['exam_time']} in {event['room']}\n"
            )
        f.flush()
        os.fsync(f.fileno())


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
        for key in ("message_id", "course_code", "exam_date", "exam_time", "room", "student_ids"):
            event[key]
        if not isinstance(event["student_ids"], list):
            raise TypeError("student_ids must be a list")
    except (ValueError, KeyError, TypeError):
        say(f"POISON message, moved to {QUEUE}.dead: {body[:60]!r}")
        ch.basic_nack(method.delivery_tag, requeue=False)
        return

    message_id = event["message_id"]

    if is_seen(message_id):
        say(f"skip duplicate {message_id[:8]}")
        ch.basic_ack(method.delivery_tag)
        return

    try:
        send_emails(event)
    except TemporaryError as error:
        retry_or_dead(ch, method, props, body, attempt, error)
        return

    mark_seen(message_id)
    say(f"sent {message_id[:8]} for {event['course_code']} ({len(event['student_ids'])} email(s))")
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