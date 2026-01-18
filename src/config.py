"""Configuration management using pydantic-settings."""

from enum import Enum
from pathlib import Path
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMProvider(str, Enum):
    """Supported LLM providers."""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram
    telegram_bot_token: str = Field(..., description="Telegram bot token from BotFather")

    # LLM Provider
    llm_provider: LLMProvider = Field(
        default=LLMProvider.OPENAI, description="LLM provider to use"
    )

    # OpenAI
    openai_api_key: Optional[str] = Field(default=None, description="OpenAI API key")
    openai_model: str = Field(default="gpt-4-turbo-preview", description="OpenAI model name")

    # Anthropic
    anthropic_api_key: Optional[str] = Field(default=None, description="Anthropic API key")
    anthropic_model: str = Field(
        default="claude-3-opus-20240229", description="Anthropic model name"
    )

    # Polymarket
    polymarket_api_base: str = Field(
        default="https://gamma-api.polymarket.com",
        description="Polymarket Gamma API base URL",
    )
    polymarket_clob_api_base: str = Field(
        default="https://clob.polymarket.com",
        description="Polymarket CLOB API base URL for order book data",
    )

    # Database
    database_path: str = Field(default="data/bot.db", description="SQLite database path")

    # Monitoring defaults
    default_poll_interval_seconds: int = Field(
        default=60, ge=10, le=3600, description="Default polling interval in seconds"
    )
    default_spread_threshold: float = Field(
        default=0.03, ge=0.001, le=0.5, description="Default spread threshold for alerts"
    )
    default_target_usd: float = Field(
        default=100.0, ge=1.0, le=100000.0, description="Default target USD for VWAP calculation"
    )
    default_cooldown_minutes: int = Field(
        default=30, ge=1, le=1440, description="Default cooldown between alerts in minutes"
    )
    default_delta_improvement: float = Field(
        default=0.005,
        ge=0.001,
        le=0.1,
        description="Minimum improvement to trigger new alert",
    )

    # Logging
    log_level: str = Field(default="INFO", description="Logging level")

    # Optional quiet hours
    quiet_hours_start: Optional[int] = Field(
        default=None, ge=0, le=23, description="Start of quiet hours (24h format)"
    )
    quiet_hours_end: Optional[int] = Field(
        default=None, ge=0, le=23, description="End of quiet hours (24h format)"
    )
    user_timezone: str = Field(default="UTC", description="User timezone for quiet hours")

    @field_validator("llm_provider", mode="before")
    @classmethod
    def validate_llm_provider(cls, v: str) -> LLMProvider:
        """Validate and convert LLM provider string."""
        if isinstance(v, LLMProvider):
            return v
        return LLMProvider(v.lower())

    def validate_llm_config(self) -> None:
        """Validate that the selected LLM provider has required credentials."""
        if self.llm_provider == LLMProvider.OPENAI and not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required when using OpenAI provider")
        if self.llm_provider == LLMProvider.ANTHROPIC and not self.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is required when using Anthropic provider")

    def ensure_database_dir(self) -> Path:
        """Ensure the database directory exists and return the path."""
        db_path = Path(self.database_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return db_path


# Global settings instance (lazy loaded)
_settings: Optional[Settings] = None


def get_settings() -> Settings:
    """Get or create the global settings instance."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reload_settings() -> Settings:
    """Force reload settings from environment."""
    global _settings
    _settings = Settings()
    return _settings
