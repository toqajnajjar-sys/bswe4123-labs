"""Lab 4 - send one enrollment with a request id that you choose."""
import sys
import httpx

rid = sys.argv[1] if len(sys.argv) > 1 else "lab4-test-1"
reply = httpx.post(
    "http://localhost:8004/exams",
    headers={"X-Request-ID": rid},
    json={
        "exam_id": "EXAM-0500",
        "course_code": "BSWE4321",
        "day": "2027-07-01",
        "start_hour": 10,
        "end_hour": 12,
        "students": 25,
    },
    timeout=10.0,
)
print(f"status {reply.status_code} · X-Request-ID {reply.headers.get('X-Request-ID')}")
print(reply.text)