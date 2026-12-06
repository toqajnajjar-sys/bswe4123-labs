import httpx

SCHED = "http://localhost:8004"
ROOM = "http://localhost:8003"

cases = [
    ("valid exam", "POST", f"{SCHED}/exams",
     {"exam_id": "EXAM-0001", "course_code": "BSWE4321", "day": "2027-06-01",
      "start_hour": 9, "end_hour": 11, "students": 30}),
    ("bad course code", "POST", f"{SCHED}/exams",
     {"exam_id": "EXAM-0002", "course_code": "bswe", "day": "2027-06-01",
      "start_hour": 9, "end_hour": 11, "students": 30}),
    ("three problems", "POST", f"{SCHED}/exams",
     {"exam_id": "bad", "course_code": "BSWE4321", "day": "2027-06-01",
      "start_hour": 11, "end_hour": 10, "students": 0}),
    ("student count 0", "POST", f"{SCHED}/exams",
     {"exam_id": "EXAM-0003", "course_code": "BSWE4321", "day": "2027-06-01",
      "start_hour": 9, "end_hour": 10, "students": 0}),
    ("no room (same slot x5)", "POST", f"{SCHED}/exams",
     {"exam_id": "EXAM-0004", "course_code": "BSWE4321", "day": "2027-06-01",
      "start_hour": 9, "end_hour": 11, "students": 30}),
    ("route not found", "GET", f"{SCHED}/unknown", None),
]

with httpx.Client(timeout=10.0) as c:
    for title, method, url, body in cases:
        try:
            r = c.request(method, url, json=body)
            print(f"\n{title}: {r.status_code} rid={r.headers.get('X-Request-ID')}")
            print(" ", r.text[:300])
        except httpx.ConnectError:
            print(f"\n{title}: cannot connect to {url}")