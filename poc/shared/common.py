"""What every service shares: settings, JSON logs, request context, the error format, the app factory."""
from __future__ import annotations

import json
import os
import socket
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

NAME = os.getenv("SERVICE_NAME", "local")            # logical name, the same as the DNS name
HOST = socket.gethostname()                          # this instance (the container id in Docker)
PORT = int(os.getenv("SERVICE_PORT", "8000"))
HTTP_TIMEOUT_S = float(os.getenv("HTTP_TIMEOUT_S", "2.0"))

request_id: ContextVar[str] = ContextVar("request_id", default="-")
served_by: ContextVar[dict] = ContextVar("served_by")     # {service: instance} collected along the call chain
started: ContextVar[float] = ContextVar("started")
calls: ContextVar[list] = ContextVar("calls")           # calls this instance made, each with the calls it caused


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def log(msg: str, **fields) -> None:
    line = {"ts": now(), "service": NAME, "host": HOST, "requestId": request_id.get(), "msg": msg, **fields}
    print(json.dumps(line, ensure_ascii=False), flush=True)


def begin(rid: str | None = None) -> str:
    """Start the context of one request or one event."""
    rid = rid or uuid.uuid4().hex[:12]
    request_id.set(rid)
    served_by.set({NAME: HOST})
    calls.set([])
    started.set(time.perf_counter())
    return rid


def meta() -> dict:
    elapsed = round((time.perf_counter() - started.get()) * 1000, 1)
    return {"requestId": request_id.get(), "servedBy": dict(served_by.get()), "elapsedMs": elapsed,
            "calls": list(calls.get([]))}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, service: str | None = None, headers: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.service, self.headers = service or NAME, headers


def create_app(title: str, description: str, **kwargs) -> FastAPI:
    app = FastAPI(title=title, version="0.1.0", description=description + " All numbers are mocks.", **kwargs)

    @app.middleware("http")
    async def context(request: Request, call_next):
        rid = begin(request.headers.get("x-request-id"))
        response = await call_next(request)
        response.headers["X-Request-Id"] = rid
        response.headers["X-Served-By"] = f"{NAME}@{HOST}"
        if request.url.path != "/health":
            log("request", method=request.method, path=request.url.path, status=response.status_code,
                ms=meta()["elapsedMs"])
        return response

    @app.exception_handler(ApiError)
    async def api_error(_: Request, e: ApiError):
        body = {"error": {"code": e.code, "message": e.message, "service": e.service, "requestId": request_id.get()}}
        return JSONResponse(body, status_code=e.status, headers=e.headers)

    @app.get("/health", include_in_schema=False)
    def health():
        return {"status": "ok", "service": NAME, "host": HOST}

    return app
