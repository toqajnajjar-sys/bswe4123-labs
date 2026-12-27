import json
import os
import uuid
from datetime import datetime, timezone
from messaging import publish_exam_scheduled
import pika

RABBIT_URL = os.getenv("RABBIT_URL", "amqp://guest:guest@localhost:5672/%2F")
EXCHANGE = "university"
DEAD_EXCHANGE = "university.dead"
BINDING_KEY = "exam.scheduled"

NOTIFY_QUEUE = "exam.notifications"
TIMETABLE_QUEUE = "exam.timetable"


def connect() -> pika.BlockingConnection:
    params = pika.URLParameters(RABBIT_URL)
    params.socket_timeout = 2
    params.connection_attempts = 1
    return pika.BlockingConnection(params)


def declare(ch, queue: str, binding_key: str = BINDING_KEY) -> None:
    
    ch.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
    ch.exchange_declare(DEAD_EXCHANGE, exchange_type="direct", durable=True)

    ch.queue_declare(f"{queue}.dead", durable=True)
    ch.queue_bind(f"{queue}.dead", DEAD_EXCHANGE, routing_key=queue)

    ch.queue_declare(
        queue,
        durable=True,
        arguments={
            "x-dead-letter-exchange": DEAD_EXCHANGE,
            "x-dead-letter-routing-key": queue,
        },
    )
    ch.queue_bind(queue, EXCHANGE, routing_key=binding_key)


def publish(routing_key: str, event: dict, message_id: str | None = None) -> str:
    
    message_id = message_id or uuid.uuid4().hex
    body = {
        "message_id": message_id,
        "type": routing_key,
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **event,
    }

    with connect() as conn:
        ch = conn.channel()
        ch.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
        ch.basic_publish(
            exchange=EXCHANGE,
            routing_key=routing_key,
            body=json.dumps(body),
            properties=pika.BasicProperties(
                delivery_mode=2,
                message_id=message_id,
                content_type="application/json",
            ),
        )
    return message_id


def publish_exam_scheduled(
    course_code: str,
    exam_date: str,
    exam_time: str,
    room: str,
    student_ids: list[str],
    exam_id: str | None = None,
    message_id: str | None = None,
) -> str:
    
    event = {
        "course_code": course_code,
        "exam_date": exam_date,
        "exam_time": exam_time,
        "room": room,
        "student_ids": student_ids,
    }
    if exam_id:
        event["exam_id"] = exam_id
    return publish(BINDING_KEY, event, message_id=message_id)