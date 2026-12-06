import random, httpx

SCHED = "http://localhost:8004"
codes = ["BSWE4321", "BSWE4123", "BSWE3311", "BSWE3420", "BSWE2210"]
days = ["2027-06-01", "2027-06-02", "2027-06-03", "2027-06-04", "2027-06-05"]

with httpx.Client(timeout=30.0) as c:
    statuses = {}
    for i in range(50):
        body = {"exam_id": f"EXAM-{i:04d}",
                "course_code": random.choice(codes),
                "day": random.choice(days),
                "start_hour": random.randint(8, 15),
                "end_hour": random.randint(16, 20),
                "students": random.randint(1, 200)}
        r = c.post(f"{SCHED}/exams", json=body)
        statuses[r.status_code] = statuses.get(r.status_code, 0) + 1
        print(i, r.status_code, r.headers.get("X-Request-ID"))
    print("final:", statuses)