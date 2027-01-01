import sys, httpx
SCHEDULER = "http://localhost:8002"

def call(method, path, **kw):
    try:
        r = httpx.request(method, f"{SCHEDULER}{path}", timeout=5.0, **kw)
        return r.status_code, r.text
    except httpx.HTTPError as e:
        return "UNKNOWN", str(e)

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit("usage: uni.py <schedule-exam|list-exams> ...")
    cmd = sys.argv[1]
    if cmd == "schedule-exam":
        print(call("POST", "/exams", json={
            "course_code": sys.argv[2], "room_code": sys.argv[3],
            "student_id": sys.argv[4], "date": sys.argv[5]}))
    elif cmd == "list-exams":
        print(call("GET", "/exams"))