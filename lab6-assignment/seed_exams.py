"""Publish test exam.scheduled events.

Usage:
    python seed_exams.py 30
    SEND_SLEEP=0.2 python seed_exams.py 30
    python seed_exams.py 30 --poison
"""
import os
import sys
import time

import pika

from messaging import (
    connect,
    declare,
    publish_exam_scheduled,
    NOTIFY_QUEUE,
    TIMETABLE_QUEUE,
    BINDING_KEY,
    EXCHANGE,
)

count = int(sys.argv[1]) if len(sys.argv) > 1 else 30
sleep_between = float(os.getenv("SEND_SLEEP", "0"))

with connect() as conn:
    ch = conn.channel()
    declare(ch, NOTIFY_QUEUE, BINDING_KEY)
    declare(ch, TIMETABLE_QUEUE, BINDING_KEY)

for n in range(1, count + 1):
    course = f"BSWE{4321 + (n % 3)}"
    day = f"2026-01-{1 + (n % 28):02d}"
    exam_time = f"{9 + (n % 8):02d}:00"
    room = f"R{(n % 12) + 1}"
    students = [f"1202{n:05d}", f"1203{n:05d}"]

    mid = publish_exam_scheduled(
        course_code=course,
        exam_date=day,
        exam_time=exam_time,
        room=room,
        student_ids=students,
        exam_id=f"EX-{n:03d}",
    )
    print(f"published exam {n:>2}: {mid[:8]} {course} {day} {exam_time} {room}")
    if sleep_between:
        time.sleep(sleep_between)

if "--poison" in sys.argv:
    with connect() as conn:
        conn.channel().basic_publish(
            exchange=EXCHANGE,
            routing_key=BINDING_KEY,
            body=b"{this is not JSON",
            properties=pika.BasicProperties(delivery_mode=2),
        )
    print("published one poison message")