"""Database models and connection management."""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import aiosqlite
from pydantic import BaseModel, Field

from src.config import get_settings

logger = logging.getLogger(__name__)


class WatchedMarket(BaseModel):
    """Model for a watched market in the database."""

    id: Optional[int] = None
    user_id: int = Field(..., description="Telegram user ID")
    market_id: str = Field(..., description="Polymarket market ID")
    market_url: str = Field(..., description="Original market URL")
    market_title: str = Field(..., description="Market title")
    is_active: bool = Field(default=True, description="Whether monitoring is active")
    poll_interval_seconds: int = Field(default=60, description="Polling interval")
    spread_threshold: float = Field(default=0.03, description="Alert threshold")
    target_usd: float = Field(default=100.0, description="Target USD for VWAP")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_checked_at: Optional[datetime] = None
    last_alerted_at: Optional[datetime] = None
    last_spread: Optional[float] = None
    outcome_data: Optional[str] = None  # JSON string of last outcome prices


class UserSettings(BaseModel):
    """User-specific settings."""

    id: Optional[int] = None
    user_id: int = Field(..., description="Telegram user ID")
    spread_threshold: float = Field(default=0.03)
    target_usd: float = Field(default=100.0)
    cooldown_minutes: int = Field(default=30)
    delta_improvement: float = Field(default=0.005)
    quiet_hours_start: Optional[int] = None
    quiet_hours_end: Optional[int] = None
    timezone: str = Field(default="UTC")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class AlertHistory(BaseModel):
    """History of sent alerts."""

    id: Optional[int] = None
    user_id: int
    market_id: str
    alert_type: str = Field(default="arbitrage")
    spread: float
    message: str
    sent_at: datetime = Field(default_factory=datetime.utcnow)


class Database:
    """SQLite database manager for persistence."""

    def __init__(self, db_path: Optional[str] = None):
        """
        Initialize database connection.

        Args:
            db_path: Path to SQLite database file
        """
        settings = get_settings()
        self.db_path = Path(db_path or settings.database_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._connection: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        """Establish database connection and initialize tables."""
        self._connection = await aiosqlite.connect(str(self.db_path))
        self._connection.row_factory = aiosqlite.Row
        await self._create_tables()
        logger.info(f"Database connected: {self.db_path}")

    async def close(self) -> None:
        """Close database connection."""
        if self._connection:
            await self._connection.close()
            self._connection = None
            logger.info("Database connection closed")

    async def _get_connection(self) -> aiosqlite.Connection:
        """Get active connection, connecting if necessary."""
        if self._connection is None:
            await self.connect()
        return self._connection  # type: ignore

    async def _create_tables(self) -> None:
        """Create database tables if they don't exist."""
        conn = await self._get_connection()

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS watched_markets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                market_id TEXT NOT NULL,
                market_url TEXT NOT NULL,
                market_title TEXT NOT NULL,
                is_active BOOLEAN DEFAULT TRUE,
                poll_interval_seconds INTEGER DEFAULT 60,
                spread_threshold REAL DEFAULT 0.03,
                target_usd REAL DEFAULT 100.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_checked_at TIMESTAMP,
                last_alerted_at TIMESTAMP,
                last_spread REAL,
                outcome_data TEXT,
                UNIQUE(user_id, market_id)
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS user_settings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER UNIQUE NOT NULL,
                spread_threshold REAL DEFAULT 0.03,
                target_usd REAL DEFAULT 100.0,
                cooldown_minutes INTEGER DEFAULT 30,
                delta_improvement REAL DEFAULT 0.005,
                quiet_hours_start INTEGER,
                quiet_hours_end INTEGER,
                timezone TEXT DEFAULT 'UTC',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS alert_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                market_id TEXT NOT NULL,
                alert_type TEXT DEFAULT 'arbitrage',
                spread REAL NOT NULL,
                message TEXT,
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_watched_user
            ON watched_markets(user_id, is_active)
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_alerts_user_market
            ON alert_history(user_id, market_id, sent_at)
        """)

        await conn.commit()

    # Watched Markets CRUD

    async def add_watched_market(self, market: WatchedMarket) -> int:
        """Add a market to watchlist."""
        conn = await self._get_connection()

        cursor = await conn.execute(
            """
            INSERT INTO watched_markets
            (user_id, market_id, market_url, market_title, poll_interval_seconds,
             spread_threshold, target_usd)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, market_id) DO UPDATE SET
                is_active = TRUE,
                market_url = excluded.market_url,
                market_title = excluded.market_title,
                poll_interval_seconds = excluded.poll_interval_seconds,
                spread_threshold = excluded.spread_threshold,
                target_usd = excluded.target_usd
            """,
            (
                market.user_id,
                market.market_id,
                market.market_url,
                market.market_title,
                market.poll_interval_seconds,
                market.spread_threshold,
                market.target_usd,
            ),
        )
        await conn.commit()
        return cursor.lastrowid or 0

    async def remove_watched_market(self, user_id: int, market_id: str) -> bool:
        """Remove a market from watchlist (soft delete)."""
        conn = await self._get_connection()

        cursor = await conn.execute(
            """
            UPDATE watched_markets
            SET is_active = FALSE
            WHERE user_id = ? AND market_id = ?
            """,
            (user_id, market_id),
        )
        await conn.commit()
        return cursor.rowcount > 0

    async def get_watched_markets(self, user_id: int) -> list[WatchedMarket]:
        """Get all active watched markets for a user."""
        conn = await self._get_connection()

        cursor = await conn.execute(
            """
            SELECT * FROM watched_markets
            WHERE user_id = ? AND is_active = TRUE
            ORDER BY created_at DESC
            """,
            (user_id,),
        )
        rows = await cursor.fetchall()
        return [WatchedMarket(**dict(row)) for row in rows]

    async def get_all_active_watches(self) -> list[WatchedMarket]:
        """Get all active watched markets across all users."""
        conn = await self._get_connection()

        cursor = await conn.execute(
            """
            SELECT * FROM watched_markets
            WHERE is_active = TRUE
            ORDER BY last_checked_at ASC NULLS FIRST
            """
        )
        rows = await cursor.fetchall()
        return [WatchedMarket(**dict(row)) for row in rows]

    async def update_market_check(
        self,
        user_id: int,
        market_id: str,
        spread: Optional[float] = None,
        outcome_data: Optional[dict] = None,
    ) -> None:
        """Update market after a check."""
        conn = await self._get_connection()

        outcome_json = json.dumps(outcome_data) if outcome_data else None

        await conn.execute(
            """
            UPDATE watched_markets
            SET last_checked_at = CURRENT_TIMESTAMP,
                last_spread = COALESCE(?, last_spread),
                outcome_data = COALESCE(?, outcome_data)
            WHERE user_id = ? AND market_id = ?
            """,
            (spread, outcome_json, user_id, market_id),
        )
        await conn.commit()

    async def update_market_alert(
        self, user_id: int, market_id: str, spread: float
    ) -> None:
        """Update market after sending an alert."""
        conn = await self._get_connection()

        await conn.execute(
            """
            UPDATE watched_markets
            SET last_alerted_at = CURRENT_TIMESTAMP,
                last_spread = ?
            WHERE user_id = ? AND market_id = ?
            """,
            (spread, user_id, market_id),
        )
        await conn.commit()

    async def get_watched_market(
        self, user_id: int, market_id: str
    ) -> Optional[WatchedMarket]:
        """Get a specific watched market."""
        conn = await self._get_connection()

        cursor = await conn.execute(
            """
            SELECT * FROM watched_markets
            WHERE user_id = ? AND market_id = ? AND is_active = TRUE
            """,
            (user_id, market_id),
        )
        row = await cursor.fetchone()
        return WatchedMarket(**dict(row)) if row else None

    async def market_resolved(self, market_id: str) -> None:
        """Mark all watches for a market as inactive (market resolved)."""
        conn = await self._get_connection()

        await conn.execute(
            """
            UPDATE watched_markets
            SET is_active = FALSE
            WHERE market_id = ?
            """,
            (market_id,),
        )
        await conn.commit()

    # User Settings CRUD

    async def get_user_settings(self, user_id: int) -> UserSettings:
        """Get user settings, creating defaults if not exists."""
        conn = await self._get_connection()

        cursor = await conn.execute(
            "SELECT * FROM user_settings WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()

        if row:
            return UserSettings(**dict(row))

        # Create default settings
        settings = UserSettings(user_id=user_id)
        await self.save_user_settings(settings)
        return settings

    async def save_user_settings(self, settings: UserSettings) -> None:
        """Save user settings."""
        conn = await self._get_connection()

        await conn.execute(
            """
            INSERT INTO user_settings
            (user_id, spread_threshold, target_usd, cooldown_minutes,
             delta_improvement, quiet_hours_start, quiet_hours_end, timezone)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                spread_threshold = excluded.spread_threshold,
                target_usd = excluded.target_usd,
                cooldown_minutes = excluded.cooldown_minutes,
                delta_improvement = excluded.delta_improvement,
                quiet_hours_start = excluded.quiet_hours_start,
                quiet_hours_end = excluded.quiet_hours_end,
                timezone = excluded.timezone,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                settings.user_id,
                settings.spread_threshold,
                settings.target_usd,
                settings.cooldown_minutes,
                settings.delta_improvement,
                settings.quiet_hours_start,
                settings.quiet_hours_end,
                settings.timezone,
            ),
        )
        await conn.commit()

    # Alert History

    async def add_alert(self, alert: AlertHistory) -> int:
        """Record an alert in history."""
        conn = await self._get_connection()

        cursor = await conn.execute(
            """
            INSERT INTO alert_history
            (user_id, market_id, alert_type, spread, message)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                alert.user_id,
                alert.market_id,
                alert.alert_type,
                alert.spread,
                alert.message,
            ),
        )
        await conn.commit()
        return cursor.lastrowid or 0

    async def get_last_alert(
        self, user_id: int, market_id: str
    ) -> Optional[AlertHistory]:
        """Get the most recent alert for a market."""
        conn = await self._get_connection()

        cursor = await conn.execute(
            """
            SELECT * FROM alert_history
            WHERE user_id = ? AND market_id = ?
            ORDER BY sent_at DESC
            LIMIT 1
            """,
            (user_id, market_id),
        )
        row = await cursor.fetchone()
        return AlertHistory(**dict(row)) if row else None

    async def get_recent_alerts(
        self, user_id: int, limit: int = 10
    ) -> list[AlertHistory]:
        """Get recent alerts for a user."""
        conn = await self._get_connection()

        cursor = await conn.execute(
            """
            SELECT * FROM alert_history
            WHERE user_id = ?
            ORDER BY sent_at DESC
            LIMIT ?
            """,
            (user_id, limit),
        )
        rows = await cursor.fetchall()
        return [AlertHistory(**dict(row)) for row in rows]


# Singleton database instance
_database: Optional[Database] = None


async def get_database() -> Database:
    """Get or create the global database instance."""
    global _database
    if _database is None:
        _database = Database()
        await _database.connect()
    return _database


async def close_database() -> None:
    """Close the global database instance."""
    global _database
    if _database is not None:
        await _database.close()
        _database = None
