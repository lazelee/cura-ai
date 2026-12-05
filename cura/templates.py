"""Approved message templates. Every message to a mother comes from here."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .config import DATA_DIR, SUPPORTED_LANGUAGES, get_settings

TEMPLATES_PATH = DATA_DIR / "templates" / "messages.json"


@lru_cache(maxsize=1)
def _load(path: Path = TEMPLATES_PATH) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    for key, by_lang in data["messages"].items():
        missing = [lang for lang in SUPPORTED_LANGUAGES if lang not in by_lang]
        if missing:
            raise ValueError(f"template {key!r} is missing languages: {missing}")
    return data


def keys() -> list[str]:
    return sorted(_load()["messages"])


def status() -> str:
    return _load()["status"]


def localize_label(label: str, language: str) -> str:
    """'Week 2' -> '第2周' etc. Labels are stored in English."""
    match = re.fullmatch(r"(Day|Week|Month) (\d+)", label)
    if not match:
        return label
    unit, n = match.group(1).lower(), match.group(2)
    return _load()["labels"][unit][language].format(n=n)


def render(key: str, language: str, **fields: str) -> str:
    settings = get_settings()
    messages = _load()["messages"]
    if key not in messages:
        raise KeyError(f"no template {key!r}")
    text = messages[key].get(language) or messages[key]["en"]
    values = {"program": settings.program_name, "unit": settings.health_unit, "name": "", "label": ""}
    values.update(fields)
    if values.get("label"):
        values["label"] = localize_label(values["label"], language)
    return text.format(**values)
