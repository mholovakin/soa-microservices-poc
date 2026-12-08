"""The message bus on Redis Streams. Only this module knows which broker is used.

One stream per event type (`ev:<type>`), one consumer group per listening service. Instances of a service
share the group, so each event is handled by one of them; a different service has its own group and gets
its own copy. An event is acknowledged after the handler returns (at-least-once delivery), therefore the
handlers must tolerate a repeated event.
"""
from __future__ import annotations

import os
import threading
import time
import uuid
from typing import Callable

import redis

from .common import HOST, begin, log, now
from .events import EVENTS, Envelope

BUS_URL = os.getenv("BUS_URL", "redis://redis:6379/0")


def connect(url: str) -> redis.Redis:
    return redis.Redis.from_url(url, decode_responses=True)       # connects on first use


def publish(bus: redis.Redis, type_: str, payload: dict, request_id: str) -> Envelope:
    payload = EVENTS[type_][0](**payload).model_dump()            # check against the contract
    event = Envelope(event_id=uuid.uuid4().hex, type=type_, created_at=now(), request_id=request_id, payload=payload)
    bus.xadd(f"ev:{type_}", {"data": event.model_dump_json()}, maxlen=1000, approximate=True)
    log("event published", type=type_, eventId=event.event_id)
    return event


def consume(bus: redis.Redis, group: str, types: list[str], handler: Callable[[Envelope], None],
            stop: threading.Event | None = None) -> None:
    """Read events of the given types as a member of `group` until `stop` is set."""
    stop = stop or threading.Event()
    position = {f"ev:{t}": "0" for t in types}                    # first what this instance got but did not finish
    while not stop.is_set():
        try:
            for stream in position:
                try:
                    bus.xgroup_create(stream, group, id="0", mkstream=True)
                except redis.ResponseError:                       # the group exists already
                    pass
            batch = bus.xreadgroup(group, HOST, position, count=1, block=1000)
            if not any(messages for _, messages in batch or []):
                position = {stream: ">" for stream in position}   # then only new events
                continue
            for stream, messages in batch:
                for message_id, fields in messages:
                    event = Envelope.model_validate_json(fields["data"])
                    begin(event.request_id)
                    log("event received", type=event.type, eventId=event.event_id)
                    handler(event)
                    bus.xack(stream, group, message_id)
        except Exception as e:                                    # broker or handler failed: the event stays
            log("consumer error", error=f"{type(e).__name__}: {e}")   # pending and is tried again
            position = {stream: "0" for stream in position}
            time.sleep(1)
