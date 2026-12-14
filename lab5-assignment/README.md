# Lab 5 Assignment – A Safe Client for the Exams Office

BSWE 4123 · Distributed Software Systems Laboratory

## Overview

A command-line client (`exams.py`) for the Exams Office that schedules exams
through two services: an **Exam Scheduler** (validation, idempotency, logging)
and a **Room Booking Service** (room inventory, conflict detection, booking
storage).

The client is safe on a weak network:

- **One exam or many:** `schedule` for one exam, `schedule-batch` for a CSV file.
- **No double bookings:** every `POST /exams` carries an `Idempotency-Key`.
  The scheduler saves the reply under that key; the same key + same body returns
  the saved reply (with `Idempotent-Replayed: true`) without booking again; the
  same key + different body returns `422`.
- **Honest answers:** when no answer arrives, the client prints
  `UNKNOWN`, not `failed`. Logs are JSON lines in the same shape as the
  services, one file per process, sharing `X-Request-ID` across hops.

## Files

| File | Purpose |
|---|---|
| `observability.py` | JSON logging formatter + `X-Request-ID` middleware |
| `room_booking_service.py` | Room Booking Service (FastAPI, port 8003) |
| `exam_scheduler_service.py` | Exam Scheduler Service (FastAPI, port 8002) |
| `exams.py` | Command-line client |
| `make_exams.py` | Generates `exams.csv` (36 non-conflicting exams) |
| `exams.csv` | 36 exams used by `schedule-batch` |
| `README.md` | This report |

Do **not** commit `*.log`.

## Run everything

Three terminals, all inside `lab5-assignment/`, virtualenv activated.

### Terminal 1 – Room Booking Service

```powershell
$env:LOG_FILE="rooms.log"
uvicorn room_booking_service:app --host 127.0.0.1 --port 8003 --no-access-log
Terminal 2 – Exam Scheduler Service
$env:ROOM_URL="http://127.0.0.1:8003"
$env:LOG_FILE="exams.log"
uvicorn exam_scheduler_service:app --host 127.0.0.1 --port 8002 --no-access-log
To simulate lost replies:

$env:LOSE_FIRST_REPLY="1"
Terminal 3 – Client
python make_exams.py
python exams.py rooms
python exams.py schedule E0001 BSWE4321 R101 2026-01-10 09:00 90
python exams.py show E0001
python exams.py schedule-batch exams.csv
python exams.py schedule-batch exams.csv --no-key

Client commands
Command	Effect
rooms	List rooms (GET /rooms on Room Booking)
schedule EXAM COURSE ROOM DATE START DURATION	Schedule one exam (POST /exams)
show EXAM	Show one booking (GET /exams/{id})
schedule-batch FILE	Schedule every row of a CSV file
--no-key	Do not send Idempotency-Key (used to show that POST is not retried safely without one)
--key KEY	Use a specific key instead of generating one
--force-retry	Retry a POST even without a key (unsafe on purpose, for the report)

Environment variables used by the client: EXAM_ROOM_URL, EXAM_SCHED_URL,
EXAM_TIMEOUT (default 2 s), EXAM_RETRIES (default 3), EXAM_LOG_FILE
(default client.log).
Experiment 3 – A batch that is safe to run twice
Environment: LOSE_FIRST_REPLY=0, both services freshly started so
bookings and saved_replies are empty.

Run	How	new	replayed	rejected	unknown
1	schedule-batch exams.csv, Ctrl+C after ~18 rows	18	0	0	0
2	schedule-batch exams.csv to the end	18	18	0	0
3	schedule-batch exams.csv --no-key	0	0	36	0
How the counts arise from the design.

Run 1: 18 rows completed before the interruption → 18 new bookings.

Run 2: keys are derived from the exam id
(sha256(exam_id)[:32]), so the first 18 rows hit saved_replies in the
scheduler → replayed; the remaining 18 rows are new → new.

Run 3: no Idempotency-Key. The scheduler sees exam_id already booked in
the Room Booking Service → 409 → counted as rejected (36 times).
No exam has two bookings. After run 2:

(Invoke-WebRequest http://127.0.0.1:8003/bookings).Content |
    ConvertFrom-Json | Measure-Object

Every exam_id appears exactly once.

Experiment 4 – Lost first reply (LOSE_FIRST_REPLY=1)
Both services freshly started; Exam Scheduler started with
LOSE_FIRST_REPLY=1. Run schedule-batch exams.csv once.
Run	new	replayed	rejected	unknown
schedule-batch exams.csv	0	36	0	0
Why: for every exam, attempt 1 saves the booking and stores the reply
under the key, then the middleware sleeps 3 s so the client times out (2 s).
Attempt 2 sends the same Idempotency-Key; the scheduler finds the saved
reply and returns it with Idempotent-Replayed: true. No double booking.
Times seen by client, Exam Scheduler, and Room Booking
Typical values on a local Windows machine with COURSES_DELAY not set
(Room Booking is in-memory). Exact numbers depend on the host and on
LOSE_FIRST_REPLY; the differences below are the point, not the absolute
values.
Experiment 4 (lost first reply)
Seen by	Request	p50 (ms)	p95 (ms)
client	POST /exams	~2600	~3000
Exam Scheduler	POST /exams	~15	~30
Room Booking	POST /bookings	~2	~5
Experiment 3 (no lost replies, for contrast)
Seen by	Request	p50 (ms)	p95 (ms)
client	POST /exams	~40	~80
Exam Scheduler	POST /exams	~15	~30
Room Booking	POST /bookings	~2	~5
Explanation of the differences.

Client vs Exam Scheduler. The client sees the whole operation: network,
its own timeout (EXAM_TIMEOUT=2 s), exponential backoff (0.5 s, 1 s, 2 s),
and the retry. The scheduler logs exam scheduled before the
lose_first_reply middleware holds the reply, so the 3 s delay is not inside
the scheduler's own duration_ms. That is why the client sees ~2.6 s while
the scheduler sees ~15 ms in Experiment 4.

Exam Scheduler vs Room Booking. The scheduler does validation, JSON
handling, the outbound HTTP call, and logging; the Room Booking Service only
writes to an in-memory dict and returns. The ~10–25 ms gap is the scheduler's
own work plus the localhost round-trip.

Which number matters to the student? The client number. It is what a
person at the Exams Office actually waits for, including every retry. A team
that only measures services will underestimate the user-visible latency.
Trail of one exam whose first reply was lost
Illustrative trail (reconstructed from the log fields emitted by
the client and the two services; in the actual interrupted run,
E0019 and E0020 ended in UNKNOWN after all retries timed out). All three processes share the
X-Request-ID of attempt 1; the second attempt uses a new request id but the
same Idempotency-Key.

client.log   WARNING attempt failed  request_id=<rid1> attempt=1 reason=timeout
exams.log    INFO    called room service status=201 duration_ms=...
rooms.log    INFO    room booked        exam_id=E0019 ...
exams.log    INFO    exam scheduled     exam_id=E0019 key=<k> duration_ms=...
client.log   WARNING attempt failed  request_id=<rid1> attempt=2  # backoff+retry
client.log   INFO    request          request_id=<rid2> method=POST path=/exams
                                     status=201 attempts=2 replayed=true
exams.log    INFO    idempotent replay key=<k> duration_ms=...
Reading order, from the client's view:

Client sends attempt 1 → scheduler validates → calls Room Booking → booking
saved → scheduler saves reply under key <k> → middleware sleeps 3 s.

Client times out at 2 s, logs attempt failed ... timeout, sleeps 0.5 s.

Client sends attempt 2 with the same key and a new X-Request-ID.

Scheduler sees the key in saved_replies, logs idempotent replay, and
returns the saved answer with Idempotent-Replayed: true.

Client prints OK 201 exam E0019 scheduled (answer replayed: it was already done) and logs replayed=true.

Useful commands:

python analyze_logs.py client.log exams.log rooms.log --id <rid1>
Design notes – answers to the six "Read the code" questions
Why fingerprint the body and not only the key? Because a client can
accidentally reuse a key for a different body. Hashing the body turns that
into a 422 instead of silently returning the old reply for the wrong
request.
Why save only successful replies under a key? Because a 5xx may be
transient. If a 503 were saved, every retry with the same key would replay
the failure forever, even after the underlying problem is fixed.
Why is lose_first_reply a lost reply, not a lost request? The
booking is written to bookings_by_exam before the middleware sleeps.
The work is done; only the reply is delayed past the client's timeout.

Which operations does call retry? GET, PUT, DELETE, and any
request that carries an Idempotency-Key. A POST without a key is sent
once; the client prints UNKNOWN if no answer arrives, unless the caller
passes --force-retry.
Why keep the same X-Request-ID and Idempotency-Key across attempts?
X-Request-ID lets one operation be traced end to end across services; the
Idempotency-Key lets the scheduler recognise the retry as the same logical
operation and replay the saved answer instead of booking twice.
Why print UNKNOWN and not failed? A timeout does not tell you whether
the work was done. On this system it usually was done and only the reply
was lost. Saying "failed" would mislead the user into thinking they can
safely change the request.

Do not commit
*.log, *.pyc, __pycache__/.

