"""Application configuration for DisasterRelief AI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "disaster_relief.db"


@dataclass(frozen=True)
class Settings:
    app_name: str = "DisasterRelief AI"
    database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH.as_posix()}")
    weather_api_key: str = os.getenv("WEATHER_API_KEY", "")
    osrm_base_url: str = os.getenv("OSRM_BASE_URL", "")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    simulation_tick_seconds: float = float(os.getenv("SIMULATION_TICK_SECONDS", "2.5"))


settings = Settings()
