import sys
from messaging import connect

queue = sys.argv[1] if len(sys.argv) > 1 else "exam.notifications.dead"

with connect() as conn:
    ch = conn.channel()
    ch.queue_declare(queue, durable=True)

    held = []
    n = 0
    while True:
        method, props, body = ch.basic_get(queue, auto_ack=False)
        if method is None:
            break
        n += 1
        headers = props.headers or {}
        x_death = headers.get("x-death", [{}])
        reason = x_death[0].get("reason", "?") if x_death else "?"
        attempts = headers.get("x-attempt", 1)
        print(f"{n:>3}. reason={reason:<9} attempts={attempts} {body[:70]!r}")
        held.append(method.delivery_tag)

    for tag in held:
        ch.basic_nack(tag, requeue=True)

    print(f"{n} message(s) in {queue}")