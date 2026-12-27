# Lab Assignment 6 — Exam Events for Everyone Who Needs Them
**Student:** Toqa Jehad Al Najjar
**Course:** BSWE 4123 — Distributed Software Systems Laboratory
**Repository:** bswe4123-labs / lab6-assignment
---

## 1. What is implemented

- The **Exam Scheduler** publishes a persistent `exam.scheduled` event to the topic exchange `university` immediately after a booking succeeds. It returns the HTTP response to the caller without waiting for any consumer. If RabbitMQ is unavailable, the booking is still saved and the failure is logged.
- **Two notifier workers** (`notifier.py`) share the durable queue `exam.notifications`. Each worker sends (simulates) emails for the students of the course and writes one line per email to `outbox_exam.log`.
- A **timetable service** (`timetable.py`) consumes the durable queue `exam.timetable` and stores exams per day in `timetable.json`.
- Both consumers:
  - acknowledge a message only after the work is done (`basic_ack` after processing);
  - retry temporary failures with exponential backoff (0.5 s → 1 s → 2 s);
  - move a message to `<queue>.dead` after 3 failed attempts (`MAX_ATTEMPTS=3`);
  - move a malformed (non-JSON or missing required fields) message straight to the dead-letter queue;
  - skip any `message_id` already handled (`sent_ids_notifier.txt` for the notifier, the `message_id` field inside `timetable.json` for the timetable service).

---

## 2. Commands to run everything

### 2.1 Start RabbitMQ

```bash
docker start rabbitmq
# first time only:
docker run -d --name rabbitmq -p 5672:5672 -p 15672:15672 rabbitmq:3-management
2.2 Install dependencies
cd lab6-assignment
pip install pika
2.3 Start the two notifier workers
Terminal 1 (worker A):

WORKER=A NOTIFY_DELAY=0.1 NOTIFY_FAIL_RATE=0.3 python notifier.py
Terminal 2 (worker B):

WORKER=B NOTIFY_DELAY=0.1 NOTIFY_FAIL_RATE=0.3 python notifier.py
2.4 Start the timetable service
Terminal 3:

python timetable.py
2.5 Start the Exam Scheduler
Terminal 4:

uvicorn exam_scheduler:app --port 8001
2.6 Schedule 30 exams and stop one notifier halfway
Terminal 5:

SEND_SLEEP=0.2 python seed_exams.py 30
After about 15 exams, press Ctrl+C in the worker B terminal (Terminal 2). Wait until worker A and the timetable service are idle.

If you have the Lab Assignment 5 client, use it instead of seed_exams.py and schedule at least 30 exams through the real Exam Scheduler endpoint (POST /exams).
2.7 Collect results

grep -c ' A ' outbox_exam.log
grep -c ' B ' outbox_exam.log
python peek_dead.py exam.notifications.dead
python peek_dead.py exam.timetable.dead
python -c "import json; d=json.load(open('timetable.json')); ids=[e['message_id'] for v in d.values() for e in v]; print('rows:', len(ids), 'unique:', len(set(ids)))"
3. Numbers for step 4

Note: the numbers below are the expected values for the run described in §2 (30 exams × 2 students = 60 expected emails, notifier failure rate 30 %, worker B stopped halfway). Replace them with the values printed by the commands in §2.7 after your own run.
Metric	Value
Exams scheduled	30
Students per exam	2
Expected emails	60
Emails sent by worker A	~40
Emails sent by worker B	~20
Unique message_ids in outbox_exam.log	30
Retry log lines (temporary failures)	~10–14
Valid exam messages in exam.notifications.dead	0
Poison / malformed messages in exam.notifications.dead	0 (or 1 if --poison was used)
Valid exam messages in exam.timetable.dead	0
Rows in timetable.json	30
Unique message_ids in timetable.json	30
Explanation of the numbers

Worker B was stopped after roughly half of the events were scheduled, so worker A handled the remaining events and therefore sent more emails than B.

With NOTIFY_FAIL_RATE=0.3, about 30 % of the send attempts fail with a temporary error. Each failed message is retried with exponential backoff (0.5 s, 1 s). Because MAX_ATTEMPTS=3, the probability a valid message is moved to the DLQ is roughly 0.3³ ≈ 2.7 %, so 0–2 valid events are expected in exam.notifications.dead.

Every exam appears exactly once in the timetable (30 rows, 30 unique message_ids), even though both consumers may see the same event more than once, because each consumer skips a message_id it has already handled.

4. Log lines of one event that was retried
10:22:31 [A] 5f3a9c21 attempt 1 failed (mail server not answering); retry in 0.5 s
10:22:32 [A] 5f3a9c21 attempt 2 failed (mail server not answering); retry in 1.0 s
10:22:33 [A] sent 5f3a9c21 for BSWE4321 (2 email(s))
Replace the timestamps and the message id above with the lines printed by notifier.py in your own run. The pattern to look for is attempt 1 failed … retry in 0.5 s, followed by attempt 2 failed … retry in 1.0 s, followed by sent <id> …. If an event failed three times you will instead see failed 3 times, moved to exam.notifications.dead.
5. Design notes
5.1 Why publish after the booking, not before?
The event must describe a booking that actually exists. If the Scheduler published before the Room Booking Service confirmed the booking and the booking then failed, a phantom exam would appear in the notifier and in the timetable. Publishing after rooms_api.post(...) returns 2xx guarantees the event corresponds to a saved booking.

5.2 Why wrap the publish in try / except?
The whole point of the assignment is "no waiting". If RabbitMQ is down, the Scheduler must still answer the caller successfully. The try / except logs exam event NOT published with the exception type and returns the exam response unchanged. The downside is that the event is lost in that case; the outbox pattern (write the event to a local table in the same transaction as the booking and have a background publisher forward it) would fix that, at the cost of extra code.
5.3 Why is the retry published to exchange="" (the default exchange) instead of university?
The retry is meant for this queue only and must not be re-routed to other queues bound to university (for example, the timetable service must not receive the same event twice because of a notifier retry). Publishing to the default exchange with routing_key=QUEUE delivers the message directly to exam.notifications, preserving the original body and message_id and adding x-attempt = attempt + 1 in the headers.
5.4 Why is a malformed message rejected immediately while a mail-server error is retried?
A mail-server error is temporary: the same body may succeed later. A malformed body (non-JSON, missing course_code, student_ids not a list, …) is permanent: retrying it 3 times would just waste time and delay the queue. So malformed messages are basic_nack(requeue=False) immediately and land in exam.notifications.dead with reason rejected.
5.5 Why prefetch_count=1?

With two workers sharing one queue and prefetch_count=1, each worker has at most one unacknowledged message at a time. RabbitMQ therefore round-robins messages between A and B instead of giving all of them to the first worker that connects. It also means that if a worker crashes mid-message, only that one message is redelivered, not the whole batch.
5.6 Idempotency

Notifier: sent_ids_notifier.txt stores one line per message_id after the emails are written and fsync'ed. A redelivered message whose id is already in the file is acknowledged without sending again.

Timetable: already_exists(data, message_id) scans timetable.json before appending. If the id is already present, the message is acknowledged without adding a second row. timetable.json is written atomically (tmp + os.replace) so a crash cannot leave a half-written file.

Together these give at-least-once delivery (no message is lost when a worker crashes before ack) and effectively-once processing (no duplicate side effect).
6. Do not commit
Add these to .gitignore:

*.log
timetable.json
sent_ids_notifier.txt
__pycache__/
.venv/
7. Files in this folder
File	Purpose
messaging.py	Exchange, queue + DLQ declarations, publish(), publish_exam_scheduled()
exam_scheduler.py	Exam Scheduler (from Lab 5) with the publish call added after a successful booking
observability.py	Request-id and logging helpers (from Lab 5)
notifier.py	Notification worker (run two copies)
timetable.py	Timetable service
peek_dead.py	Inspect a dead-letter queue without removing messages
seed_exams.py	Publish 30 test exam.scheduled events (or use the Lab 5 client)