import os, socket, uuid, json
import httpx, pika
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

ROOMS_URL  = os.getenv("ROOMS_URL",  "http://rooms:8001")
RABBIT_URL = os.getenv("RABBIT_URL", "amqp://guest:guest@rabbitmq:5672/%2F")

app       = FastAPI(title="Exam Scheduler")
rooms_api = httpx.Client(base_url=ROOMS_URL, timeout=2.0)
exams: dict[str, dict] = {}

class Exam(BaseModel):
    course_code: str
    room_code:   str
    student_id:  str
    date:        str

def publish(event: dict):
    try:
        conn = pika.BlockingConnection(pika.URLParameters(RABBIT_URL))
        ch = conn.channel()
        ch.queue_declare(queue="exam_events", durable=True)
        ch.basic_publish(
            exchange="", routing_key="exam_events",
            body=json.dumps(event),
            properties=pika.BasicProperties(delivery_mode=2),
        )
        conn.close()
    except pika.exceptions.AMQPConnectionError:
        raise HTTPException(503, "Message broker is not reachable")

@app.get("/health/live")
def live():
    return {"status": "ok"}

@app.get("/health/ready")
def ready():
    try:
        rooms_api.get("/health/live", timeout=1.0).raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(503, "Room Booking Service is not reachable")
    return {"status": "ready", "container": socket.gethostname(), "exams": len(exams)}

@app.post("/exams")
def schedule_exam(exam: Exam):
    try:
        r = rooms_api.get(f"/rooms/{exam.room_code}", timeout=2.0)
        r.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise HTTPException(e.response.status_code, f"Room check failed: {e.response.text}")
    except httpx.HTTPError:
        raise HTTPException(503, "Room Booking Service is not reachable")
    eid = str(uuid.uuid4())
    rec = {"exam_id": eid, **exam.dict()}
    exams[eid] = rec
    publish({"event": "exam_scheduled", "exam_id": eid,
             "student_id": exam.student_id,
             "course_code": exam.course_code,
             "room_code":   exam.room_code})
    return rec

@app.get("/exams/{exam_id}")
def get_exam(exam_id: str):
    if exam_id not in exams:
        raise HTTPException(404, "Exam not found")
    return exams[exam_id]

@app.get("/exams")
def list_exams():
    return list(exams.values())