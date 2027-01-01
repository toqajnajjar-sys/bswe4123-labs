"""Lab 7 - from inside a container, create rooms through the name 'rooms' and check them.

Usage:  docker compose exec scheduler python seed_rooms.py
"""
import httpx

codes = ["R101", "R102", "R103", "R104", "R105"]

print("=== PUT each room ===")
for code in codes:
    reply = httpx.put(
        f"http://rooms:8001/rooms/{code}",
        json={"code": code, "name": f"Room {code}", "capacity": 40},
    )
    print(f"PUT {code}: {reply.status_code}")

print("\n=== Asking for each room 3 times ===")
for code in codes:
    answers = []
    for _ in range(3):
        with httpx.Client() as client:          # new connection each time => new DNS lookup
            answers.append(client.get(f"http://rooms:8001/rooms/{code}").status_code)
    print(f"GET {code}: {answers}")

print("\n=== Who answered /health/ready (6 lookups) ===")
for _ in range(6):
    with httpx.Client() as client:
        try:
            r = client.get("http://rooms:8001/health/ready").json()
            print(f"  container={r.get('container','?')}  rooms={r.get('rooms','?')}")
        except Exception as e:
            print(f"  ERROR: {e}")