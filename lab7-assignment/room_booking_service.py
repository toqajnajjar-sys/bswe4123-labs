import socket
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Room Booking Service")
rooms: dict[str, dict] = {}

class Room(BaseModel):
    code: str
    name: str
    capacity: int


@app.get("/health/live")
def live():
    return {"status": "ok"}

@app.get("/health/ready")
def ready():
    return {"status": "ready", "container": socket.gethostname(), "rooms": len(rooms)}

@app.put("/rooms/{code}")
def upsert_room(code: str, room: Room):
    rooms[code] = {"code": code, "name": room.name, "capacity": room.capacity}
    return rooms[code]

@app.get("/rooms/{code}")
def get_room(code: str):
    if code not in rooms:
        raise HTTPException(404, f"Room {code} not found")
    return rooms[code]

@app.get("/rooms")
def list_rooms():
    return list(rooms.values())