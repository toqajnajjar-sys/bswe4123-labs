import os
import socket
import time

import redis

r = redis.Redis.from_url(
    os.getenv("REDIS_URL", "redis://redis:6379/0"),
    decode_responses=True,
)

ME = socket.gethostname()
KEY = "leader:exam-reminder"
LEASE_MS = int(os.getenv("LEASE_MS", "6000"))
EVERY_S = float(os.getenv("EVERY_S", "2"))

RENEW = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('pexpire', KEYS[1], ARGV[2])
end
return 0
"""


def am_i_leader() -> bool:
    if r.eval(RENEW, 1, KEY, ME, LEASE_MS) == 1:
        return True

    return bool(r.set(KEY, ME, nx=True, px=LEASE_MS))


was_leader = False
round_no = 0

while True:
    try:
        leader = am_i_leader()

        if leader and not was_leader:
            print(f"[{ME}] I am the leader now", flush=True)

        if not leader and was_leader:
            print(f"[{ME}] I lost the leadership", flush=True)

        was_leader = leader

        if leader:
            round_no += 1
            r.incr("reminders:sent")
            print(
                f"[{ME}] round {round_no}: reminder sent to all students",
                flush=True,
            )
        else:
            print(
                f"[{ME}] waiting (leader is {r.get(KEY)})",
                flush=True,
            )

    except redis.RedisError as error:
        print(f"[{ME}] Redis error: {type(error).__name__}", flush=True)
        was_leader = False

    time.sleep(EVERY_S)