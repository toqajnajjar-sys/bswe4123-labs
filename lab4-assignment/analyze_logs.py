import json, sys, statistics

def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]

paths = [p for p in sys.argv[1:] if not p.startswith("--")]
lines = [l for p in paths for l in load(p)]

# p50/p95 of POST /exams
durs = [l["duration_ms"] for l in lines
        if l.get("service") == "scheduler" and l.get("path") == "/exams"
        and l.get("status") == 201]
durs.sort()
def pct(p): return durs[int(len(durs) * p) - 1] if durs else None
print("POST /exams successful:", len(durs))
print("p50:", pct(0.50), "p95:", pct(0.95))

# requests that succeeded only after a retry: exam_id appears with a retry log
retried = {l["exam_id"] for l in lines if l.get("message") == "retrying"}
print("succeeded after retry (approx):", len(retried))

# full trail of one request
if "--id" in sys.argv:
    rid = sys.argv[sys.argv.index("--id") + 1]
    for l in sorted([l for l in lines if l.get("request_id") == rid], key=lambda x: x["time"]):
        print(json.dumps(l))