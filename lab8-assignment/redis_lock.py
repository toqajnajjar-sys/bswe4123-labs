import time
import uuid

import redis

RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""


class LockNotAcquired(Exception):
    pass


class RedisLock:
    def __init__(self, r: redis.Redis, name: str, ttl_ms: int = 5000, wait_s: float = 10.0):
        self.r = r
        self.key = f"lock:{name}"
        self.ttl_ms = ttl_ms
        self.wait_s = wait_s
        self.token = uuid.uuid4().hex
        self.released_in_time = None

    def acquire(self) -> None:
        deadline = time.monotonic() + self.wait_s
        while True:
            
            if self.r.set(self.key, self.token, nx=True, px=self.ttl_ms):
                return
            if time.monotonic() > deadline:
                raise LockNotAcquired(self.key)
            time.sleep(0.02)

    def release(self) -> bool:
        
        self.released_in_time = self.r.eval(RELEASE, 1, self.key, self.token) == 1
        return self.released_in_time

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()
        return False