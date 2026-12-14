import json
import logging
import os
import uuid
from contextvars import ContextVar
from datetime import datetime

from starlette.middleware.base import BaseHTTPMiddleware

_rid = ContextVar("rid", default="-")


def request_id():
    return _rid.get()


class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {
            "time": datetime.now().isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": record.name,
            "request_id": _rid.get(),
            "message": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if fields:
            entry.update(fields)
        return json.dumps(entry, ensure_ascii=False)


def setup(app, service):
    logger = logging.getLogger(service)
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False

    handler = logging.FileHandler(
        os.getenv("LOG_FILE", f"{service}.log"), encoding="utf-8"
    )
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)

    class RequestIdMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
            token = _rid.set(rid)
            try:
                response = await call_next(request)
                response.headers["X-Request-ID"] = rid
                return response
            finally:
                _rid.reset(token)

    app.add_middleware(RequestIdMiddleware)
    return logger