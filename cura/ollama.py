"""Minimal client for IBM Granite running locally through Ollama (no SDK needed).

Endpoints used (Ollama REST API, https://github.com/ollama/ollama/blob/main/docs/api.md):
- POST {OLLAMA_URL}/api/chat  with "stream": false; the reply text is in message.content
- GET  {OLLAMA_URL}/api/tags  lists the models pulled on this machine

The model runs on this machine, so no message data leaves it. Reply text is
never logged, and errors carry only the HTTP status or the exception type.
"""

from __future__ import annotations

from typing import Any

import requests

from .config import Settings, get_settings

TIMEOUT_SECONDS = 60  # local models are slow on laptops


class OllamaError(RuntimeError):
    pass


def _url(path: str, settings: Settings | None = None) -> str:
    return (settings or get_settings()).ollama_url + path


# Keep the model loaded between replies. Ollama's default unloads it after 5 idle minutes, and
# the cold start that follows can time out and turn a reply yellow.
KEEP_ALIVE = "30m"


def chat(model: str, system: str, user: str, format: dict | str | None = None,
         settings: Settings | None = None) -> str:
    """One chat turn at temperature 0. Returns the assistant's message.content.

    `format` is a JSON schema (Ollama structured output). If this Ollama
    rejects the schema, retry once with plain JSON mode.
    """
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
        "options": {"temperature": 0},
        "keep_alive": KEEP_ALIVE,
    }
    if format is not None:
        payload["format"] = format
    resp = requests.post(_url("/api/chat", settings), json=payload, timeout=TIMEOUT_SECONDS)
    if resp.status_code != 200 and isinstance(format, dict):
        payload["format"] = "json"
        resp = requests.post(_url("/api/chat", settings), json=payload, timeout=TIMEOUT_SECONDS)
    if resp.status_code != 200:
        raise OllamaError(f"Ollama chat failed: HTTP {resp.status_code}")
    try:
        content = resp.json()["message"]["content"]
    except (ValueError, KeyError, TypeError):
        raise OllamaError("Ollama chat returned an unexpected response shape") from None
    if not isinstance(content, str):
        raise OllamaError("Ollama chat returned no text")
    return content


def list_models(settings: Settings | None = None) -> list[str]:
    """Names of the models pulled on this machine, e.g. ['granite4.1:8b']."""
    resp = requests.get(_url("/api/tags", settings), timeout=TIMEOUT_SECONDS)
    if resp.status_code != 200:
        raise OllamaError(f"Ollama tags failed: HTTP {resp.status_code}")
    try:
        return [m["name"] for m in resp.json().get("models", [])]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise OllamaError("Ollama tags returned an unexpected response shape") from None


def has_model(name: str, available: list[str]) -> bool:
    """'granite4.1:8b' matches itself; a name without a tag also matches ':latest'."""
    wanted = name if ":" in name else f"{name}:latest"
    return name in available or wanted in available
