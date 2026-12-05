"""Settings, read from environment variables (and a local .env file if present).

Clinical thresholds live here so they are in one place and easy to review
with the clinical advisor. Every value marked CLINICAL is a placeholder until
it is signed off.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

SUPPORTED_LANGUAGES = ("en", "pa", "zh", "ar")
LANGUAGE_NAMES = {"en": "English", "pa": "Punjabi", "zh": "Mandarin", "ar": "Arabic"}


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


@dataclass(frozen=True)
class ClinicalSettings:
    # CLINICAL: EPDS total-score cut-offs. Canadian research has used 10 and 13.
    epds_yellow_at: int = 10
    epds_red_at: int = 13
    # CLINICAL: model confidence below this becomes yellow for a nurse to read.
    min_model_confidence: float = 0.7
    # No-reply ladder, in hours after a check-in question is sent.
    reminder_after_hours: int = 24
    nurse_call_after_hours: int = 48
    # A no-reply goes red only if her last reply was concerning within this many days.
    concerning_lookback_days: int = 14


@dataclass(frozen=True)
class Settings:
    db_path: Path = field(default_factory=lambda: ROOT / _env("CURA_DB_PATH", "var/cura.db"))
    program_name: str = field(default_factory=lambda: _env("CURA_PROGRAM_NAME", "Cura"))
    health_unit: str = field(default_factory=lambda: _env("CURA_HEALTH_UNIT", "Toronto Public Health (demo)"))
    timezone: str = field(default_factory=lambda: _env("CURA_TIMEZONE", "America/Toronto"))
    # Default quiet hours (local time). Scheduled check-ins wait; safety replies never wait.
    quiet_start_hour: int = 21
    quiet_end_hour: int = 8
    send_hour: int = 10
    ai_mode: str = field(default_factory=lambda: _env("CURA_AI_MODE", "offline"))
    watsonx_url: str = field(default_factory=lambda: _env("WATSONX_URL", "https://ca-tor.ml.cloud.ibm.com"))
    watsonx_api_key: str = field(default_factory=lambda: _env("WATSONX_API_KEY"))
    watsonx_project_id: str = field(default_factory=lambda: _env("WATSONX_PROJECT_ID"))
    watsonx_classifier_model: str = field(
        default_factory=lambda: _env("WATSONX_CLASSIFIER_MODEL", "ibm/granite-3-3-8b-instruct"))
    watsonx_guardian_model: str = field(
        default_factory=lambda: _env("WATSONX_GUARDIAN_MODEL", "ibm/granite-guardian-3-8b"))
    watsonx_api_version: str = field(default_factory=lambda: _env("WATSONX_API_VERSION", "2024-10-08"))
    clinical: ClinicalSettings = field(default_factory=ClinicalSettings)


def get_settings() -> Settings:
    return Settings()
