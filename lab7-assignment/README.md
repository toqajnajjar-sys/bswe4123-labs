# Lab 7 Assignment — The Exam System in One Command

**Student:** Toqa Jehad Al Najjar
**Course:** BSWE 4123 — Distributed Software Systems Laboratory

---

## One command to start

```bash
docker compose up --build -d

Everything starts in the right order from an empty machine. Stop with docker compose down -v.

Output of docker compose ps (clean startup)
NAME                          IMAGE                       COMMAND                  SERVICE     STATUS                    PORTS
lab7-assignment-notifier-1    lab7-assignment-notifier    "python notifier.py"     notifier    Up 10 seconds
lab7-assignment-rabbitmq-1    rabbitmq:3-management       "docker-entrypoint.s…"   rabbitmq    Up 36 seconds (healthy)   0.0.0.0:15672->15672/tcp
lab7-assignment-rooms-1       lab7-assignment-rooms       "uvicorn room_bookin…"   rooms       Up 36 seconds (healthy)
lab7-assignment-scheduler-1   lab7-assignment-scheduler   "uvicorn exam_schedu…"   scheduler   Up 10 seconds (healthy)   0.0.0.0:8002->8002/tcp
Only scheduler:8002 and rabbitmq:15672 are published on the host. rooms and notifier are internal only.

1. Dockerfile
FROM python:3.12-slim

RUN useradd --create-home --uid 1000 --shell /bin/bash appuser

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN chown appuser:appuser /app
COPY --chown=appuser:appuser *.py ./

USER appuser
ENV PYTHONUNBUFFERED=1

CMD ["python", "-c", "print('choose a command in compose.yaml')"]

Measurements
Measurement	Value
Image size (docker images)	221 MB (compressed 53.4 MB)
First build (docker compose up --build -d)	32.2 s
Rebuild after editing one .py file	5.9 s — only COPY --chown=appuser:appuser *.py ./ and later layers rebuild; the pip install layer is CACHED
Rebuild after editing requirements.txt	~40 s — COPY requirements.txt changes, so pip install runs again

Why the libraries layer is reused: COPY requirements.txt and RUN pip install come before COPY *.py. Docker's layer cache keys on file content; editing a .py file does not touch the requirements.txt layer, so pip install is not re-executed.

.dockerignore excludes __pycache__/, *.pyc, *.log, *.csv, *.md, .venv/, .git/, .env, docker-compose* — only the files the image actually needs are copied.

Non-root: USER appuser (uid 1000). RUN chown appuser:appuser /app and COPY --chown=appuser:appuser *.py ./ ensure the notifier can write outbox.log in /app.

2. compose.yaml
The full file is in compose.yaml. Key properties:

Settings from .env: RABBIT_URL, ROOMS_URL, PYTHONUNBUFFERED are loaded via env_file: .env for every service.

Service-name discovery: scheduler uses http://rooms:8001 (not localhost), the notifier uses amqp://guest:guest@rabbitmq:5672/%2F. No IP addresses anywhere.

Published on the host: only scheduler:8002 and rabbitmq:15672. rooms and notifier publish nothing.

Startup order: scheduler.depends_on uses condition: service_healthy for both rooms and rabbitmq. notifier.depends_on uses condition: service_healthy for rabbitmq.

3. Health checks, startup order, and failure recovery
Endpoints added to both services
GET /health/live → {"status":"ok"} — the process is running. Used by Docker to decide on restart.

GET /health/ready → {"status":"ready",...} — can serve requests now. On scheduler, readiness calls rooms_api.get("/health/live") and returns 503 if the Room Booking Service is unreachable.

Why live and ready differ: live must not depend on anyone else, so the container can be restarted when the process itself dies. ready must reflect the real ability to serve, so it depends on downstream services. On scheduler, live stays 200 even when rooms is down; ready flips to 503.

RabbitMQ health check — the critical fix
First attempt (wrong):

test: ["CMD", "rabbitmq-diagnostics", "-q", "ping"]
ping only checks that the Erlang VM is alive. RabbitMQ reported healthy after 9 s, while the AMQP listener on port 5672 was not yet accepting connections. Result:

scheduler started early → publish() raised an uncaught AMQPConnectionError → POST /exams returned 500.

notifier hit AMQPConnectionError five times: retry in 1s, 2s, 4s, 8s, 16s = 31 s before connecting.

Fix:

test: ["CMD", "rabbitmq-diagnostics", "-q", "check_port_connectivity"]
timeout: 10s
start_period: 30s
check_port_connectivity waits until every listener (including AMQP 5672) accepts TCP connections. After the fix, rabbitmq stayed health: starting for ~28 s, then scheduler and notifier started with no backoff messages.
I also wrapped publish() in try/except pika.exceptions.AMQPConnectionError to return 503 instead of 500 if the broker ever goes down after startup.
Startup order (clean run)
Order	Service	Becomes healthy at
1	rooms	~7–8 s
2	rabbitmq	~28–36 s (check_port_connectivity)
3	scheduler	~10 s after rabbitmq healthy
4	notifier	starts after rabbitmq healthy

Experiment 3 — stop rooms and observe
docker compose stop rooms
Observation	Result
scheduler status after 15 s	unhealthy (3 failed checks × 5 s)
POST /exams while rooms is down	(503, '{"detail":"Room Booking Service is not reachable"}')
GET /health/live on scheduler while down	200 {"status":"ok"}
GET /health/ready on scheduler while down	503
docker compose start rooms → scheduler healthy again	within ~10 s
First POST /exams after recovery (before re-seed)	404 — "Room R101 not found" (in-memory state was lost when rooms restarted)
After seed_rooms.py again	200

Takeaway for the report: health recovery ≠ data recovery. rooms stores rooms in a Python dict; restarting the container empties it. Real production systems move state to a shared store (Lab 9).
4. Scaling
4A — 3 notifiers, 30 exams
docker compose up -d --scale notifier=3
# re-seed rooms, schedule 30 exams
Worker container	Messages received
notifier-1	10
notifier-2	10
notifier-3	10
Total	30

Distribution is even because RabbitMQ dispatches round-robin and basic_qos(prefetch_count=1) prevents any worker from buffering multiple messages before ack. All three workers stay busy; none gets zero.
notifier is stateless (it consumes and writes to its own outbox.log), so scaling is safe.

4B — Can Room Booking Service run as 3 copies today?

No. Tested with docker compose up -d --scale rooms=3:

resolve.py rooms returned three addresses: 172.19.0.3, 172.19.0.6, 172.19.0.7.

All 5 PUT /rooms/{code} returned 200 — Compose DNS round-robins PUTs across the three containers.

GET /rooms/{code} was unreliable:
GET R101: [404, 200, 404]
GET R102: [200, 200, 200]
GET R103: [200, 200, 200]
GET R104: [404, 404, 404]
GET R105: [404, 404, 200]

GET /health/ready reported different room counts per container:

container=6fd2844dfe85  rooms=4
container=6d7586aa45e4  rooms=2
container=abf86c4793f9  rooms=4
Why: rooms: dict[str, dict] is per-process state. A PUT goes to one replica; subsequent GETs may go to a different replica that never saw that room, returning 404. Each container holds its own copy of the data.

What must change before scaling works:

Move the room store out of process memory into a shared stateful store — e.g. Postgres or Redis. This is the answer Lab 9 gives.

Make every read/write go to that store; the service itself becomes stateless.

No host ports on rooms (already correct — it publishes nothing).

Keep /health/ready checking the shared store, not local memory.

Until then, Room Booking Service must run as a single replica.

Summary of failures I hit and what they taught me
Failure	Root cause	Fix
POST /exams → 500, notifier retried 1→2→4→8→16 s	RabbitMQ healthcheck ping too weak; AMQP not ready	check_port_connectivity, start_period: 30s
PermissionError: 'outbox.log' in notifier logs, repeated infinitely	Container runs as appuser, /app owned by root; restart: unless-stopped + unacked message = poison loop	RUN chown appuser:appuser /app + COPY --chown=appuser:appuser *.py ./
seed_rooms.py still old inside container	Container uses image built at startup, not host filesystem	docker compose cp seed_rooms.py scheduler:/app/seed_rooms.py (or rebuild)
GET /rooms/R101 404 after rooms restarted	In-memory dict emptied on restart	Documented; real fix is shared storage (Lab 9)

