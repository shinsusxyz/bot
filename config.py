"""Configuration management for the Polymarket Telegram Bot."""

import os
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()


@dataclass
class Config:
    """Application configuration loaded from environment variables."""

    # Telegram
    telegram_bot_token: str

    # Polymarket API
    polymarket_api_base: str
    polymarket_clob_api_base: str

    # Database
    database_path: str

    # Monitoring defaults
    default_poll_interval: int
    default_spread_threshold: float
    default_target_usd: float
    default_cooldown_minutes: int
    default_delta_improvement: float

    # Logging
    log_level: str

    # Optional quiet hours
    quiet_hours_start: Optional[int]
    quiet_hours_end: Optional[int]

    def ensure_data_dir(self) -> Path:
        """Ensure the database directory exists."""
        db_path = Path(self.database_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return db_path


def load_config() -> Config:
    """Load configuration from environment variables."""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN environment variable is required")

    quiet_start = os.getenv("QUIET_HOURS_START")
    quiet_end = os.getenv("QUIET_HOURS_END")

    return Config(
        telegram_bot_token=token,
        polymarket_api_base=os.getenv(
            "POLYMARKET_API_BASE", "https://gamma-api.polymarket.com"
        ),
        polymarket_clob_api_base=os.getenv(
            "POLYMARKET_CLOB_API_BASE", "https://clob.polymarket.com"
        ),
        database_path=os.getenv("DATABASE_PATH", "data/bot.db"),
        default_poll_interval=int(os.getenv("DEFAULT_POLL_INTERVAL_SECONDS", "60")),
        default_spread_threshold=float(os.getenv("DEFAULT_SPREAD_THRESHOLD", "0.03")),
        default_target_usd=float(os.getenv("DEFAULT_TARGET_USD", "100")),
        default_cooldown_minutes=int(os.getenv("DEFAULT_COOLDOWN_MINUTES", "30")),
        default_delta_improvement=float(os.getenv("DEFAULT_DELTA_IMPROVEMENT", "0.005")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        quiet_hours_start=int(quiet_start) if quiet_start else None,
        quiet_hours_end=int(quiet_end) if quiet_end else None,
    )


# Global config instance (lazy loaded)
_config: Optional[Config] = None


def get_config() -> Config:
    """Get or create the global config instance."""
    global _config
    if _config is None:
        _config = load_config()
    return _config
