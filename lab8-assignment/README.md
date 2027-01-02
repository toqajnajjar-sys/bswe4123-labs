# Lab Assignment 8 — No Double Booking of Exam Rooms

**Student:** Toqa Jehad Al Najjar  
**ID:** 120230070  
**Course:** BSWE 4123 — Distributed Software Systems Laboratory

---

## Overview

Three copies of an Exam Scheduler run at the same time and share data in Redis.
The goal is to fix two problems:

1. **No double booking**: two requests for the same room and hour, sent to different copies at the same moment, must never both succeed.
2. **One reminder**: the daily reminder job runs in one copy only, and another copy takes over if it stops.

---

## Files

| File | Purpose |
|------|---------|
| `exam_service.py` | Exam Scheduler FastAPI service with three modes: `race`, `lock`, `atomic` |
| `redis_lock.py` | Redis distributed lock with lease (`SET NX PX`) and token-checked release (Lua) |
| `rush_exam.py` | Sends 20 bookings for the same room/hour to the three copies at the same moment |
| `reminder_scheduler.py` | Leader election with Redis lease (`LEASE_MS=6000`) |
| `compose.yaml` | Redis + 3 exam copies (host ports 9002–9004) + reminder service |
| `Dockerfile`, `requirements.txt`, `.dockerignore` | Build files |

---

## How to run

```bash
docker compose down
docker compose up --build -d --scale exam=3
docker compose ps

The three exam copies are published on host ports 9002, 9003, 9004 (container port 8002).

Verify:

curl http://localhost:9002/config
curl http://localhost:9003/config
curl http://localhost:9004/config

Step 1 — Race condition (no protection)
BOOKING_MODE: "race" in compose.yaml.

python rush_exam.py RACE-R1 10 20

Output:

answers:    {409: 13, 201: 7}
served by:  {'21bd18e8c111': 7, '9a64f693babe': 7, 'a2c967106bea': 6}
slowest:    7.30 s
whole rush: 7.31 s
booking state: {'key': 'booking:RACE-R1:10', 'booked': True, 'exam_id': 'EXAM016'}

Result: 7 bookings succeeded for the same room and hour, even though only one should. This is a race condition.

Explanation: Each request runs if r.exists(key) and, if false, sleeps WORK_DELAY=0.2s before r.set(key, ...). Because all 20 requests hit exists before any of them wrote the key, several copies all decided "not booked" and all executed SET. The WORK_DELAY widens the window between check and save, making the race easy to observe.

Step 2 — Redis lock per room and hour
BOOKING_MODE: "lock" in compose.yaml.

python rush_exam.py LOCK-R1 10 20

Output:

answers:    {409: 19, 201: 1}
served by:  {'2f5d22043111': 7, 'aa2de985f198': 7, '0744a09d77b4': 6}
slowest:    8.77 s
whole rush: 8.78 s
booking state: {'key': 'booking:LOCK-R1:10', 'booked': True, 'exam_id': 'EXAM006'}

Result: exactly 1 booking succeeded, the other 19 got 409. ✅

Explanation:

The lock key is lock:booking:<room>:<hour> (e.g. lock:booking:LOCK-R1:10), so there is one lock per room and hour. Different rooms/hours do not block each other.

SET key token NX PX 5000 gives exactly one client the lease for 5 seconds.

token = uuid4() proves ownership.

Release uses a Lua script that deletes the key only if it still holds our token — a plain DEL could delete someone else's lock if our lease expired.

The other 19 requests get 409 because, once the first request has written booking:LOCK-R1:10, the check inside the lock sees it already booked.

Total time is slightly longer than race (8.78s vs 7.31s) because each request must acquire and release the lock around WORK_DELAY=0.2.

Step 3 — One atomic operation (Lua)
BOOKING_MODE: "atomic" in compose.yaml.

The atomic Lua script in exam_service.py:

if redis.call('exists', KEYS[1]) == 1 then
    return 0
end
redis.call('set', KEYS[1], ARGV[1])
return 1

python rush_exam.py ATOMIC-R1 10 20

Output:

answers:    {409: 19, 201: 1}
served by:  {'db67e8193dfc': 7, 'dd6bccc08c29': 7, 'f9a4de106060': 6}
slowest:    7.96 s
whole rush: 7.98 s
booking state: {'key': 'booking:ATOMIC-R1:10', 'booked': True, 'exam_id': 'EXAM018'}
Result: exactly 1 booking succeeded, the other 19 got 409. ✅

Comparison of the three runs
Mode	201 (booked)	409 (rejected)	Total time	Correct?
race	7	13	7.31 s	❌ overbooking
lock	1	19	8.78 s	✅
atomic	1	19	7.98 s	✅

Which solution would I keep, and why?

I would keep the atomic Lua script for this case, because:

The critical section is only "check one key, then set that same key". Redis can do this in one atomic step, so no lock is needed.

It is faster: 7.98s vs 8.78s (~0.8s faster). No acquire / release round-trip, no lease, no token, no retry loop.

It is simpler: one Redis call per request, no waiting.

I would keep the lock instead if the critical section contained more than one Redis command or external side effects (for example: charge a card, send an email, write to another service) that cannot be expressed as one Lua script. In that case we need mutual exclusion around the whole block, and the lock with lease + token is the right tool.

Step 4 — Leader election for the reminder job
3 reminder copies run; only one leader sends reminders.

docker compose up -d --scale reminder=3
docker compose logs -f --timestamps reminder

4.1 Only one copy sends reminders
At 18:20, reminder-1 was the leader:

reminder-1  | 2027-01-02T18:20:27.349002226Z [d2cbf78d18e5] round 176: reminder sent to all students
reminder-2  | 2027-01-02T18:20:27.354905725Z [d1109d9203c7] waiting (leader is d2cbf78d18e5)
reminder-3  | 2027-01-02T18:20:28.264143104Z [c0f8a7d27569] waiting (leader is d2cbf78d18e5)

Result: Only 1 copy (reminder-1) sent reminders. The other two waited. ✅

docker compose exec redis redis-cli get leader:exam-reminder

4.2 Stopping the leader (failover)
Command in terminal 2:

docker stop lab8-assignment-reminder-1
Timeline from the logs:

Event	Time
Last lease renewal (round 298)	18:24:31.673
reminder-1 exited (code 137)	~18:24:31
reminder-2: I am the leader now	18:24:37.887
reminder-2: round 1	18:24:37.888

Failover time: ~6.2 seconds (from the last lease renewal to the new leader taking over).

Why 6.2s? The lease is LEASE_MS = 6000 (6s). When reminder-1 died, its key leader:exam-reminder stayed in Redis for the rest of the lease (until it expired by itself). The other copies keep checking every EVERY_S = 2 seconds; at the first check after the lease expired, reminder-2 ran SET leader:exam-reminder <itself> NX PX 6000 and won.
Which setting decides this? LEASE_MS. EVERY_S also matters because a copy only tries to take over when it checks.

Trade-off if you make LEASE_MS smaller:

✅ Faster failover when the leader really dies.

❌ Risk of false failover: a leader that is only slow (GC pause, network hiccup) but not dead will lose its lease, and a new leader will be elected while the old one is still working → split brain, two leaders doing the same job.

4.3 Pausing the leader (freeze, not death)

docker pause lab8-assignment-reminder-2
Start-Sleep -Seconds 10
docker unpause lab8-assignment-reminder-2
docker logs --tail 30 lab8-assignment-reminder-2

Output after unpause:

[d1109d9203c7] round 103: reminder sent to all students
[d1109d9203c7] I lost the leadership
[d1109d9203c7] waiting (leader is c0f8a7d27569)
...

What happened: while reminder-2 was frozen, its lease (6s) expired. reminder-3 took over and became the new leader. When reminder-2 woke up, it thought it was still the leader — but the first time it tried to renew, the Lua script returned 0 (the key no longer held its token). So it printed I lost the leadership and started waiting.

Why it did not keep sending reminders: because am_i_leader() only returns True after a successful RENEW (Lua) or a successful SET NX PX. After the lease expired, both fail, so it stops working.

One case where it could still send one extra reminder: the freeze can happen after am_i_leader() returned True but before r.incr("reminders:sent"). In that window, reminder-2 has already decided "I am the leader" and will execute the work (increment the counter, send the reminder) when it resumes, even though reminder-3 has already taken over. This is the exact race that fencing tokens protect against.

4.4 What a fencing token would protect against
A fencing token is a monotonically increasing number that Redis hands out to each new leader, e.g. epoch = INCR leader:exam-reminder:epoch. Every write the leader makes must carry its epoch, and the storage side refuses any epoch smaller than the largest one it has seen.

It protects against an old leader that was paused or partitioned, lost its lease, and then woke up and tried to do work. Without fencing, the old leader (epoch 5) and the new leader (epoch 6) can both send reminders for a short window, and the storage has no way to tell which one is current. With fencing, the storage rejects epoch 5, so the stale leader's work is refused. The new leader's epoch 6 is accepted.

Answers to the four "Read the code" questions
1. In take_booking_unsafe(), what can another request do between "1. check" and "2. save"? Why does WORK_DELAY make this easier to see?

Another request can read r.exists(key) before the first request executes r.set(key, ...). Because WORK_DELAY sleeps between the two, several requests can all run the check during the sleep, all see exists = false, and all execute SET. Without WORK_DELAY the window is very small and the race is harder to observe. With WORK_DELAY = 0.2s the window is 200ms wide, so 7 of 20 requests slipped through.

2. What do nx=True and px=... do in acquire()? What would happen without px if a copy crashed while holding the lock?
nx=True means "set the key only if it does not already exist" — this is what makes only one client win. px=ttl_ms sets a lease on the key: Redis deletes the key automatically after ttl_ms milliseconds. Without px, if the holder crashes, the lock key stays in Redis forever, no other copy can acquire it, and the whole system is stuck. The lease is what makes the lock self-healing.

3. Why does release() use a small Lua script instead of a plain r.delete(self.key)?
Because a plain DEL deletes whatever is at lock:<name> — even if our lease already expired and a different client now holds the lock. The Lua script checks GET == our token and only then DEL, in one atomic step inside Redis. That way we never delete someone else's lock.

4. ports: "8002-8004:8002" — why is it needed when the service has three copies?
Because docker compose up --scale exam=3 creates three containers, and each one needs a different host port so the host can tell them apart. The long syntax target: 8002, published: "8002-8004" tells Docker: "each replica listens on 8002 inside the container, and gets one host port from the range 8002–8004". Without it, all three would try to bind the same host port and the third would fail with all ports are allocated. (The short form 8002-8004:8002 is only valid when the ranges match, which is why it did not work here.)

Summary
Race is real: 7 of 20 bookings succeeded for the same room and hour.

Redis lock (per room+hour, with lease and token-checked release) fixes it: exactly 1 succeeds.

Atomic Lua also fixes it and is ~0.8s faster; I would keep atomic for single-key critical sections and the lock when the critical section has multiple steps or side effects.

Leader election works: only one reminder copy runs; after the leader stops, another copy takes over in ~6.2s (LEASE_MS = 6000).

Pause test: a frozen leader loses its lease, wakes up, notices it lost the leadership, and stops. Fencing tokens protect against the one-extra-reminder race in that window.





