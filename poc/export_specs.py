"""Write the API specifications from the code: OpenAPI 3.1 for every REST service, AsyncAPI 3.0 for the events.

    docker compose run --rm spec-export
"""
import importlib
import json
from pathlib import Path

from poc.shared.events import EVENTS, Envelope

OUT = Path("spec")
REST = {"api-gateway": "gateway", "insights-api": "insights", "roof-service": "roof", "solar-service": "solar",
        "geodata-service": "geodata", "pv-detect-api": "pv_detect"}


def openapi(module: str) -> dict:
    return importlib.import_module(f"poc.services.{module}").app.openapi()


def asyncapi() -> dict:
    schemas = {"Envelope": Envelope.model_json_schema()}
    channels, operations, messages = {}, {}, {}
    for type_, (payload, publisher, groups) in EVENTS.items():
        name = payload.__name__
        schemas[name] = payload.model_json_schema()
        messages[name] = {"name": type_, "title": f"{type_}, published by {publisher}", "payload": {"allOf": [
            {"$ref": "#/components/schemas/Envelope"},
            {"type": "object", "properties": {"payload": {"$ref": f"#/components/schemas/{name}"}}}]}}
        channels[type_] = {"address": f"ev:{type_}", "messages": {name: {"$ref": f"#/components/messages/{name}"}}}
        for action, service in [("send", publisher)] + [("receive", group) for group in groups]:
            operations[f"{service}.{action}.{name}"] = {
                "action": action, "channel": {"$ref": f"#/channels/{type_}"},
                "messages": [{"$ref": f"#/channels/{type_}/messages/{name}"}]}
    return {
        "asyncapi": "3.0.0",
        "info": {"title": "soa-microservices-poc events", "version": "0.1.0",
                 "description": "Events on Redis Streams: one stream per type, one consumer group per listening service."},
        "servers": {"bus": {"host": "redis:6379", "protocol": "redis"}},
        "channels": channels, "operations": operations,
        "components": {"messages": messages, "schemas": schemas},
    }


def write(path: Path, spec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print("written", path.as_posix())


if __name__ == "__main__":
    for service, module in REST.items():
        write(OUT / "openapi" / f"{service}.json", openapi(module))
    write(OUT / "asyncapi.json", asyncapi())
