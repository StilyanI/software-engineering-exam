import json
import logging
import random
from typing import Any

import requests
from flask import Flask, Response, jsonify
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest


PRIMARY_BACKEND = "https://jsonplaceholder.typicode.com/todos"
FALLBACK_BACKEND = "https://dummyjson.com/todos"
REQUEST_TIMEOUT_SECONDS = 5
SIMULATED_FALLBACK_PROBABILITY = 0.3

FALLBACK_COUNTER = Counter(
    "fallback_total",
    "Number of times the service switched from the primary todo backend to the fallback backend.",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        if hasattr(record, "event"):
            payload["event"] = record.event
        if hasattr(record, "from_backend"):
            payload["from_backend"] = record.from_backend
        if hasattr(record, "to_backend"):
            payload["to_backend"] = record.to_backend
        if hasattr(record, "reason"):
            payload["reason"] = record.reason

        return json.dumps(payload)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.INFO)


configure_logging()
logger = logging.getLogger("todo_service")

app = Flask(__name__)
session = requests.Session()


def normalize_todos(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return payload

    if isinstance(payload, dict) and isinstance(payload.get("todos"), list):
        return payload["todos"]

    raise ValueError("Unsupported todo payload format")


def fetch_todos_from_backend(url: str) -> list[dict[str, Any]]:
    response = session.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    return normalize_todos(response.json())


def should_simulate_fallback() -> bool:
    return random.random() < SIMULATED_FALLBACK_PROBABILITY


@app.get("/todos")
def get_todos() -> Response:
    try:
        if should_simulate_fallback():
            raise requests.RequestException(
                f"Simulated primary backend failure at probability {SIMULATED_FALLBACK_PROBABILITY}"
            )

        todos = fetch_todos_from_backend(PRIMARY_BACKEND)
        return jsonify(todos)
    except (requests.RequestException, ValueError) as primary_error:
        FALLBACK_COUNTER.inc()
        logger.warning(
            "Switching to fallback todo backend",
            extra={
                "event": "todo_backend_fallback",
                "from_backend": PRIMARY_BACKEND,
                "to_backend": FALLBACK_BACKEND,
                "reason": str(primary_error),
            },
        )

    try:
        todos = fetch_todos_from_backend(FALLBACK_BACKEND)
        return jsonify(todos)
    except (requests.RequestException, ValueError) as fallback_error:
        return jsonify(
            {
                "error": "Both todo backends are unavailable",
                "details": str(fallback_error),
            }
        ), 502


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
