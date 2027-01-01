import os, socket, json, time
import pika

RABBIT_URL = os.getenv("RABBIT_URL", "amqp://guest:guest@rabbitmq:5672/%2F")
WORKER     = os.getenv("WORKER", socket.gethostname())   

def connect_with_backoff():
    delay = 1
    while True:
        try:
            conn = pika.BlockingConnection(pika.URLParameters(RABBIT_URL))
            print(f"[{WORKER}] connected to RabbitMQ", flush=True)
            return conn
        except pika.exceptions.AMQPConnectionError as e:
            print(f"[{WORKER}] RabbitMQ not reachable ({e.__class__.__name__}); retry in {delay}s", flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 30)

def main():
    conn = connect_with_backoff()
    ch   = conn.channel()
    ch.queue_declare(queue="exam_events", durable=True)
    ch.basic_qos(prefetch_count=1)

    def on_message(ch_, method, props, body):
        ev = json.loads(body)
        print(f"[{WORKER}] notification sent for exam {ev['exam_id']} "
              f"(student {ev['student_id']}, room {ev['room_code']})", flush=True)
        with open("outbox.log", "a") as f:
            f.write(json.dumps({**ev, "worker": WORKER}) + "\n")
        ch_.basic_ack(method.delivery_tag)

    ch.basic_consume(queue="exam_events", on_message_callback=on_message)
    print(f"[{WORKER}] waiting for messages...", flush=True)
    ch.start_consuming()

if __name__ == "__main__":
    main()