"""Settings, read from environment variables (and a local .env file if present).

Clinical thresholds live here so they are in one place and easy to review
with the clinical advisor. Every value marked CLINICAL is a placeholder until
it is signed off.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

SUPPORTED_LANGUAGES = ("en", "fr", "es", "zh")
LANGUAGE_NAMES = {"en": "English", "fr": "French", "es": "Spanish", "zh": "Mandarin Chinese"}


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader so we don't need an extra dependency."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def timezone_name() -> str:
    """Read on its own so that a bad AI setting never stops modules from importing."""
    return _env("CURA_TIMEZONE", "America/Toronto")


@dataclass(frozen=True)
class ClinicalSettings:
    # CLINICAL: the text mood screen (PHQ-4 + PHQ-9 item 9). Scores per subscale are 0-6.
    phq_item9_crisis_at: int = 1      # any answer other than "Not at all" on item 9 is a crisis
    phq2_red_at: int = 3
    gad2_red_at: int = 3
    subscale_yellow_at: int = 2
    # CLINICAL: cut-offs for the EPDS that the nurse gives by phone. Canadian research has used 10 and 13.
    epds_yellow_at: int = 10
    epds_red_at: int = 13
    # CLINICAL: model confidence below this becomes yellow for a nurse to read.
    min_model_confidence: float = 0.7
    # No-reply ladder, in hours after a check-in question is sent.
    reminder_after_hours: int = 24
    nurse_call_after_hours: int = 48
    # A no-reply goes red only if her last reply was concerning within this many days.
    concerning_lookback_days: int = 14


AI_MODES = ("offline", "ollama")
# Text-message gateway. Only the simulated one exists in the prototype; a pilot adds a provider adapter.
SMS_PROVIDERS = ("simulated",)


class ConfigError(ValueError):
    """A setting is missing or wrong. Raised at startup, with a message a person can act on."""


def _holidays() -> tuple[date, ...]:
    """CURA_HOLIDAYS: ISO dates, comma-separated (e.g. 2026-12-25,2026-12-28). Days the nurses don't read."""
    days = []
    for part in _env("CURA_HOLIDAYS").split(","):
        if part.strip():
            try:
                days.append(date.fromisoformat(part.strip()))
            except ValueError:
                raise ConfigError(f"CURA_HOLIDAYS has {part.strip()!r}, which is not a date like 2026-12-25") from None
    return tuple(sorted(days))


@dataclass(frozen=True)
class Settings:
    db_path: Path = field(default_factory=lambda: ROOT / _env("CURA_DB_PATH", "var/cura.db"))
    program_name: str = field(default_factory=lambda: _env("CURA_PROGRAM_NAME", "Cura"))
    health_unit: str = field(default_factory=lambda: _env("CURA_HEALTH_UNIT", "Toronto Public Health (demo)"))
    timezone: str = field(default_factory=timezone_name)
    # Default quiet hours (local time). Scheduled check-ins wait; safety replies never wait.
    quiet_start_hour: int = 21
    quiet_end_hour: int = 8
    send_hour: int = 10
    # "offline": the labelled stand-in, for tests and dry runs. "ollama": IBM Granite running locally.
    ai_mode: str = field(default_factory=lambda: _env("CURA_AI_MODE", "offline").strip().lower())
    ollama_url: str = field(default_factory=lambda: _env("OLLAMA_URL", "http://localhost:11434").rstrip("/"))
    ollama_model: str = field(default_factory=lambda: _env("OLLAMA_MODEL").strip())
    # Telehealth line named in messages. 811 is Health811 in Ontario; 811 is not available in every province.
    health_line: str = field(default_factory=lambda: _env("HEALTH_LINE_NUMBER", "811").strip() or "811")
    # "simulated": texts are stored and shown in the dashboard; no real SMS is sent.
    sms_provider: str = field(default_factory=lambda: _env("CURA_SMS_PROVIDER", "simulated").strip().lower()
                              or "simulated")
    # CLINICAL/OPERATIONAL: confirm with the health unit. When nurses read messages (local time).
    # Messages to mothers say "today" inside these hours and name the next opening outside them.
    nurse_days: tuple[int, ...] = (0, 1, 2, 3, 4)    # Monday to Friday (Monday = 0)
    nurse_open: time = time(8, 30)
    nurse_close: time = time(16, 30)
    holidays: tuple[date, ...] = field(default_factory=_holidays)
    clinical: ClinicalSettings = field(default_factory=ClinicalSettings)

    def __post_init__(self) -> None:
        if self.ai_mode not in AI_MODES:
            raise ConfigError(
                f"CURA_AI_MODE={self.ai_mode!r} is not supported. Use 'offline' (labelled stand-in, no AI) "
                f"or 'ollama' (IBM Granite running locally through Ollama).")
        if self.sms_provider not in SMS_PROVIDERS:
            raise ConfigError(
                f"CURA_SMS_PROVIDER={self.sms_provider!r} has no adapter yet. Use 'simulated' (texts are "
                f"stored and shown in the dashboard; no real SMS is sent).")
        if self.ai_mode == "ollama" and not self.ollama_model:
            raise ConfigError(
                "CURA_AI_MODE=ollama needs OLLAMA_MODEL, for example OLLAMA_MODEL=granite4.1:8b "
                "(run 'ollama pull granite4.1:8b' first).")

    @property
    def model_name(self) -> str:
        """The label shown wherever the classifier's work appears."""
        return f"ollama:{self.ollama_model}" if self.ai_mode == "ollama" else "offline-stand-in"


def get_settings() -> Settings:
    return Settings()
