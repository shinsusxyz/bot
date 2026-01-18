"""SQLite storage for watchlist, user settings, and alert state."""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field

import aiosqlite

from config import get_config

logger = logging.getLogger(__name__)


@dataclass
class WatchedMarket:
    """A market being watched for arbitrage."""
    id: Optional[int] = None
    user_id: int = 0
    market_id: str = ""
    market_url: str = ""
    market_title: str = ""
    is_active: bool = True
    poll_interval_seconds: int = 60
    spread_threshold: float = 0.03
    target_usd: float = 100.0
    created_at: Optional[datetime] = None
    last_checked_at: Optional[datetime] = None
    last_alerted_at: Optional[datetime] = None
    last_spread: Optional[float] = None
    outcome_data: Optional[str] = None  # JSON


@dataclass
class UserSettings:
    """Per-user settings."""
    id: Optional[int] = None
    user_id: int = 0
    spread_threshold: float = 0.03
    target_usd: float = 100.0
    poll_interval: int = 60
    cooldown_minutes: int = 30
    delta_improvement: float = 0.005
    quiet_hours_enabled: bool = False
    quiet_hours_start: Optional[int] = None
    quiet_hours_end: Optional[int] = None


@dataclass
class AlertRecord:
    """Record of a sent alert."""
    id: Optional[int] = None
    user_id: int = 0
    market_id: str = ""
    spread: float = 0.0
    message: str = ""
    sent_at: Optional[datetime] = None


class Storage:
    """SQLite storage manager."""

    def __init__(self, db_path: Optional[str] = None):
        config = get_config()
        self.db_path = Path(db_path or config.database_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._connection: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        """Connect to database and create tables."""
        self._connection = await aiosqlite.connect(str(self.db_path))
        self._connection.row_factory = aiosqlite.Row
        await self._create_tables()
        logger.info(f"Database connected: {self.db_path}")

    async def close(self) -> None:
        """Close database connection."""
        if self._connection:
            await self._connection.close()
            self._connection = None

    async def _get_conn(self) -> aiosqlite.Connection:
        """Get connection, connecting if needed."""
        if self._connection is None:
            await self.connect()
        return self._connection  # type: ignore

    async def _create_tables(self) -> None:
        """Create database tables."""
        conn = await self._get_conn()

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
                poll_interval INTEGER DEFAULT 60,
                cooldown_minutes INTEGER DEFAULT 30,
                delta_improvement REAL DEFAULT 0.005,
                quiet_hours_enabled BOOLEAN DEFAULT FALSE,
                quiet_hours_start INTEGER,
                quiet_hours_end INTEGER
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS alert_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                market_id TEXT NOT NULL,
                spread REAL NOT NULL,
                message TEXT,
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_watched_user_active
            ON watched_markets(user_id, is_active)
        """)

        await conn.commit()

    # ==================== Watched Markets ====================

    async def add_watched_market(self, watch: WatchedMarket) -> int:
        """Add or update a watched market."""
        conn = await self._get_conn()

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
                watch.user_id,
                watch.market_id,
                watch.market_url,
                watch.market_title,
                watch.poll_interval_seconds,
                watch.spread_threshold,
                watch.target_usd,
            ),
        )
        await conn.commit()
        return cursor.lastrowid or 0

    async def remove_watched_market(self, user_id: int, market_id: str) -> bool:
        """Remove a market from watchlist (soft delete)."""
        conn = await self._get_conn()

        cursor = await conn.execute(
            "UPDATE watched_markets SET is_active = FALSE WHERE user_id = ? AND market_id = ?",
            (user_id, market_id),
        )
        await conn.commit()
        return cursor.rowcount > 0

    async def get_watched_markets(self, user_id: int) -> list[WatchedMarket]:
        """Get all active watched markets for a user."""
        conn = await self._get_conn()

        cursor = await conn.execute(
            "SELECT * FROM watched_markets WHERE user_id = ? AND is_active = TRUE ORDER BY created_at DESC",
            (user_id,),
        )
        rows = await cursor.fetchall()
        return [self._row_to_watched_market(row) for row in rows]

    async def get_all_active_watches(self) -> list[WatchedMarket]:
        """Get all active watched markets across all users."""
        conn = await self._get_conn()

        cursor = await conn.execute(
            "SELECT * FROM watched_markets WHERE is_active = TRUE ORDER BY last_checked_at ASC NULLS FIRST"
        )
        rows = await cursor.fetchall()
        return [self._row_to_watched_market(row) for row in rows]

    async def get_watched_market(self, user_id: int, market_id: str) -> Optional[WatchedMarket]:
        """Get a specific watched market."""
        conn = await self._get_conn()

        cursor = await conn.execute(
            "SELECT * FROM watched_markets WHERE user_id = ? AND market_id = ? AND is_active = TRUE",
            (user_id, market_id),
        )
        row = await cursor.fetchone()
        return self._row_to_watched_market(row) if row else None

    async def update_market_check(
        self,
        user_id: int,
        market_id: str,
        spread: Optional[float] = None,
        outcome_data: Optional[dict] = None,
    ) -> None:
        """Update market after a check."""
        conn = await self._get_conn()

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

    async def update_market_alert(self, user_id: int, market_id: str, spread: float) -> None:
        """Update market after sending an alert."""
        conn = await self._get_conn()

        await conn.execute(
            "UPDATE watched_markets SET last_alerted_at = CURRENT_TIMESTAMP, last_spread = ? WHERE user_id = ? AND market_id = ?",
            (spread, user_id, market_id),
        )
        await conn.commit()

    async def mark_market_resolved(self, market_id: str) -> list[int]:
        """Mark all watches for a market as inactive and return affected user IDs."""
        conn = await self._get_conn()

        cursor = await conn.execute(
            "SELECT DISTINCT user_id FROM watched_markets WHERE market_id = ? AND is_active = TRUE",
            (market_id,),
        )
        rows = await cursor.fetchall()
        user_ids = [row["user_id"] for row in rows]

        await conn.execute(
            "UPDATE watched_markets SET is_active = FALSE WHERE market_id = ?",
            (market_id,),
        )
        await conn.commit()

        return user_ids

    def _row_to_watched_market(self, row) -> WatchedMarket:
        """Convert database row to WatchedMarket."""
        return WatchedMarket(
            id=row["id"],
            user_id=row["user_id"],
            market_id=row["market_id"],
            market_url=row["market_url"],
            market_title=row["market_title"],
            is_active=bool(row["is_active"]),
            poll_interval_seconds=row["poll_interval_seconds"],
            spread_threshold=row["spread_threshold"],
            target_usd=row["target_usd"],
            created_at=self._parse_timestamp(row["created_at"]),
            last_checked_at=self._parse_timestamp(row["last_checked_at"]),
            last_alerted_at=self._parse_timestamp(row["last_alerted_at"]),
            last_spread=row["last_spread"],
            outcome_data=row["outcome_data"],
        )

    # ==================== User Settings ====================

    async def get_user_settings(self, user_id: int) -> UserSettings:
        """Get user settings, creating defaults if not exists."""
        conn = await self._get_conn()

        cursor = await conn.execute(
            "SELECT * FROM user_settings WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()

        if row:
            return self._row_to_user_settings(row)

        # Create default settings
        config = get_config()
        settings = UserSettings(
            user_id=user_id,
            spread_threshold=config.default_spread_threshold,
            target_usd=config.default_target_usd,
            poll_interval=config.default_poll_interval,
            cooldown_minutes=config.default_cooldown_minutes,
            delta_improvement=config.default_delta_improvement,
        )
        await self.save_user_settings(settings)
        return settings

    async def save_user_settings(self, settings: UserSettings) -> None:
        """Save user settings."""
        conn = await self._get_conn()

        await conn.execute(
            """
            INSERT INTO user_settings
            (user_id, spread_threshold, target_usd, poll_interval, cooldown_minutes,
             delta_improvement, quiet_hours_enabled, quiet_hours_start, quiet_hours_end)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                spread_threshold = excluded.spread_threshold,
                target_usd = excluded.target_usd,
                poll_interval = excluded.poll_interval,
                cooldown_minutes = excluded.cooldown_minutes,
                delta_improvement = excluded.delta_improvement,
                quiet_hours_enabled = excluded.quiet_hours_enabled,
                quiet_hours_start = excluded.quiet_hours_start,
                quiet_hours_end = excluded.quiet_hours_end
            """,
            (
                settings.user_id,
                settings.spread_threshold,
                settings.target_usd,
                settings.poll_interval,
                settings.cooldown_minutes,
                settings.delta_improvement,
                settings.quiet_hours_enabled,
                settings.quiet_hours_start,
                settings.quiet_hours_end,
            ),
        )
        await conn.commit()

    def _row_to_user_settings(self, row) -> UserSettings:
        """Convert database row to UserSettings."""
        return UserSettings(
            id=row["id"],
            user_id=row["user_id"],
            spread_threshold=row["spread_threshold"],
            target_usd=row["target_usd"],
            poll_interval=row["poll_interval"],
            cooldown_minutes=row["cooldown_minutes"],
            delta_improvement=row["delta_improvement"],
            quiet_hours_enabled=bool(row["quiet_hours_enabled"]),
            quiet_hours_start=row["quiet_hours_start"],
            quiet_hours_end=row["quiet_hours_end"],
        )

    # ==================== Alert History ====================

    async def add_alert(self, alert: AlertRecord) -> int:
        """Record an alert."""
        conn = await self._get_conn()

        cursor = await conn.execute(
            "INSERT INTO alert_history (user_id, market_id, spread, message) VALUES (?, ?, ?, ?)",
            (alert.user_id, alert.market_id, alert.spread, alert.message),
        )
        await conn.commit()
        return cursor.lastrowid or 0

    async def get_last_alert(self, user_id: int, market_id: str) -> Optional[AlertRecord]:
        """Get most recent alert for a market."""
        conn = await self._get_conn()

        cursor = await conn.execute(
            "SELECT * FROM alert_history WHERE user_id = ? AND market_id = ? ORDER BY sent_at DESC LIMIT 1",
            (user_id, market_id),
        )
        row = await cursor.fetchone()
        if not row:
            return None

        return AlertRecord(
            id=row["id"],
            user_id=row["user_id"],
            market_id=row["market_id"],
            spread=row["spread"],
            message=row["message"],
            sent_at=self._parse_timestamp(row["sent_at"]),
        )

    def _parse_timestamp(self, value) -> Optional[datetime]:
        """Parse timestamp from database."""
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
        return None


# Global storage instance
_storage: Optional[Storage] = None


async def get_storage() -> Storage:
    """Get or create global storage instance."""
    global _storage
    if _storage is None:
        _storage = Storage()
        await _storage.connect()
    return _storage


async def close_storage() -> None:
    """Close global storage."""
    global _storage
    if _storage is not None:
        await _storage.close()
        _storage = None
