# Lab 4 – Making the Exam Scheduler Observable

**BSWE4123 – Distributed Software Systems Laboratory**

## Folder contents

| File | Purpose |
|------|---------|
| `observability.py` | Shared request ids, JSON logs and one error format |
| `courses_service.py` | Courses Service (Lab 3 + Lab 4 validation, errors, logs) |
| `room_service.py` | Room Booking Service (failure rate 0.3) |
| `exam_scheduler.py` | Exam Scheduler Service (calls Room Booking with retries) |
| `check_errors.py` | Sends good and bad requests and prints the answers |
| `trace_one.py` | Sends one request with a chosen request id |
| `load_test.py` | Sends 50 exam requests |
| `analyze_logs.py` | Reads the JSON logs, computes p50/p95 and prints one trail |

---

## 1. How to run everything

Run all commands from inside `lab4-assignment/`, using three terminals.

### Terminal 1 – Room Booking Service (port 8003)

```powershell
$env:ROOM_FAIL_RATE="0.3"; $env:LOG_FILE="rooms.log"
uvicorn room_service:app --port 8003 --no-access-log

Terminal 2 – Exam Scheduler Service (port 8004)
powershell
$env:LOG_FILE="scheduler.log"
uvicorn exam_scheduler:app --port 8004 --no-access-log
Terminal 3 – Scripts
powershell
python check_errors.py
python trace_one.py lab4-toqa-1
python load_test.py
python analyze_logs.py scheduler.log rooms.log
Extract a request id that succeeded after a retry (PowerShell):

powershell
python -c "import json; [print(json.loads(l)['request_id']) for l in open('scheduler.log',encoding='utf-8') if 'exam scheduled' in l]"
Print the full trail for that id:

powershell
python analyze_logs.py scheduler.log rooms.log --id <request_id>
2. Step 3 – Table of six tested situations
#	Situation	Status code	What the exams office should do next
1	Valid exam, a room is free	201 Created	Nothing; the exam is scheduled and the room is returned
2	Bad input (bad course code / exam id, 0 students, end before start, past day)	422 Unprocessable Entity	Fix the fields listed in error.details and send again
3	No room is free at the requested time	409 Conflict	Pick another time or day; retrying the same request will not help
4	Room Booking answered with an error after all retries	502 Bad Gateway	Wait, then retry manually; check the Room Booking logs
5	Room Booking cannot be reached (connection refused)	503 Service Unavailable	Retry later after making sure the Room Booking Service is running
6	Room Booking is too slow (timeout)	504 Gateway Timeout	Retry later; investigate the Room Booking Service performance
3. Step 4 – Numbers from the logs
After running python load_test.py (50 exam requests, Room Booking failure rate = 0.3):

Requests sent: 50

Status distribution: final: {201: …, 409: …, 502: …} (paste the final line from load_test.py)

Requests that succeeded only after a retry: … (from the succeeded after retry line of analyze_logs.py)

POST /exams latency (successful requests):

p50 = … ms

p95 = … ms

Command used:

powershell
python analyze_logs.py scheduler.log rooms.log
Full trail of one request that succeeded on a later attempt
Request id: <paste-rid-here>

Command:

powershell
python analyze_logs.py scheduler.log rooms.log --id <paste-rid-here>
Output (all lines of this request, both services, in time order):

json
<paste the JSON lines here: the scheduler "called room service" attempt 1 with status 500,
 the scheduler "retrying" line with attempt 2, the scheduler "called room service" attempt 2
 with status 201, the scheduler "exam scheduled" line, and the room service "room booked" line>
The same request_id appears on every line, in both services, and on every retry.
4. How the request id helped
The request id (X-Request-ID) is created once (or taken from the client if present) and stored in a ContextVar, so it is correct even when many requests are handled at the same time. The Exam Scheduler forwards it to the Room Booking Service on every call and keeps it on every retry.

Because of this:

A single Select-String (or analyze_logs.py --id <rid>) gives the complete story of one exam: the incoming request, each retry with its attempt number and reason, the final Room Booking answer, and the final status.

We can tell apart two requests that arrived in the same second, and see exactly which attempt in the retry chain succeeded.

We can measure the time spent in each hop: duration_ms in the Scheduler request line minus the duration_ms of the Room Booking call shows the local processing and network overhead.

Without the request id, matching lines across two services for 50+ concurrent requests would be guesswork based on timestamps alone.
5. Answers to the "Read the code" questions
Why reuse the incoming X-Request-ID? So the same id follows the request across service boundaries, letting one search cover client → Scheduler → Room Booking.

Why a ContextVar instead of a global? A global would be overwritten by concurrent requests; a ContextVar keeps one value per request/task.

Why does the client only see "Internal server error" for a crash? To avoid leaking internal details (stack traces); the full error is kept in the log ("error" field) for operators.

What do 404, 409 and 422 have in common now? They are all returned in the same {"error": {status, message, request_id, details?}} shape, so one client routine reads them all.

6. Observations from check_errors.py
Case	Status	Meaning
Valid exam	201	Room assigned (e.g. R1)
Bad course code	422	course_code does not match ^[A-Z]{4}\d{4}$
Three problems at once	422	Three details entries in one answer: bad exam_id, end_hour before start_hour, students out of range
Student count 0	422	students must be ≥ 1
No room / Room fails	502	Room Booking returned 5xx after all retries
Unknown route	404	One-format error body with request_id
The "three problems at once" case is the important one: the service reports all problems in a single 422, so the office fixes the request once instead of looping request → error → fix.
7. .gitignore
text
*.log
__pycache__/
.venv/