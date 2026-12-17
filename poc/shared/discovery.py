"""Service discovery through the platform's DNS.

A service is known only by its logical name. Docker Compose (and a Kubernetes headless Service) answers a
name with one address per running instance, so the name is resolved again on every call: new instances are
used at once and stopped ones disappear. The addresses are used in turn, because DNS order alone does not
balance the load over keep-alive connections.
"""
from __future__ import annotations

import itertools
import socket
import time
from collections import defaultdict

import httpx

from .common import HTTP_TIMEOUT_S, PORT, ApiError, calls, request_id, served_by

SERVICES = ("insights-api", "roof-service", "solar-service", "geodata-service", "pv-detect-api")
_turn = defaultdict(itertools.count)


def resolve(service: str) -> list[str]:
    """Addresses of all running instances of a service (empty if there are none)."""
    try:
        found = socket.getaddrinfo(service, PORT, socket.AF_INET, socket.SOCK_STREAM)
    except socket.gaierror:
        return []
    return sorted({item[4][0] for item in found})


def call(service: str, method: str, path: str, timeout: float | None = None, **kwargs) -> dict:
    """Call an instance of `service`; return the JSON body or raise ApiError. Every call, failed ones too,
    is recorded in meta.calls of the caller together with the calls the callee made."""
    began = time.perf_counter()

    def record(status: int, instance: str = "", body: dict | None = None) -> None:
        calls.get([]).append({"service": service, "instance": instance, "method": method, "path": path, "status": status,
                              "ms": round((time.perf_counter() - began) * 1000, 1),
                              "calls": ((body or {}).get("meta") or {}).get("calls", [])})

    down = ApiError(503, "dependency_unavailable", f"{service} is unavailable", service)
    addresses = resolve(service)
    if not addresses:
        record(503)
        raise down
    first = next(_turn[service])
    for attempt in range(min(2, len(addresses))):           # one retry, on another instance
        url = f"http://{addresses[(first + attempt) % len(addresses)]}:{PORT}{path}"
        try:
            reply = httpx.request(method, url, headers={"X-Request-Id": request_id.get()},
                                  timeout=timeout or HTTP_TIMEOUT_S, **kwargs)
            break
        except (httpx.ConnectError, httpx.ConnectTimeout):
            continue
        except httpx.TransportError:
            record(503)
            raise down from None
    else:
        record(503)
        raise down
    body = reply.json()
    record(reply.status_code, reply.headers.get("x-served-by", "").partition("@")[2], body)
    if reply.status_code >= 400:                            # pass the error of the dependency on as it is
        error = body.get("error", {})
        raise ApiError(reply.status_code, error.get("code", "error"), error.get("message", ""), error.get("service", service))
    served_by.get().update(body.get("meta", {}).get("servedBy", {}))
    return body
