"""Alert management with anti-spam controls."""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from src.database.models import Database, UserSettings, AlertHistory
from src.monitoring.arbitrage import ArbitrageOpportunity

logger = logging.getLogger(__name__)


@dataclass
class AlertMessage:
    """Alert message ready for sending."""

    user_id: int
    market_id: str
    message: str
    spread: float
    is_new_opportunity: bool = True


class AlertManager:
    """Manages alert generation and anti-spam controls."""

    def __init__(self, db: Database):
        """
        Initialize alert manager.

        Args:
            db: Database instance for persistence
        """
        self.db = db

    async def should_send_alert(
        self,
        user_id: int,
        market_id: str,
        opportunity: ArbitrageOpportunity,
        settings: Optional[UserSettings] = None,
    ) -> bool:
        """
        Determine if an alert should be sent based on anti-spam rules.

        Rules:
        1. Spread must exceed threshold
        2. Either no previous alert, or improvement >= delta_improvement
        3. Or cooldown period has passed
        4. Not during quiet hours

        Args:
            user_id: Telegram user ID
            market_id: Market identifier
            opportunity: Detected opportunity
            settings: User settings (fetched if not provided)

        Returns:
            True if alert should be sent
        """
        if not opportunity.is_actionable:
            return False

        # Get user settings
        if settings is None:
            settings = await self.db.get_user_settings(user_id)

        # Check threshold
        if opportunity.implied_spread < settings.spread_threshold:
            logger.debug(
                f"Spread {opportunity.implied_spread:.2%} below threshold "
                f"{settings.spread_threshold:.2%}"
            )
            return False

        # Check quiet hours
        if self._is_quiet_hours(settings):
            logger.debug(f"Quiet hours active for user {user_id}")
            return False

        # Get last alert for this market
        watched = await self.db.get_watched_market(user_id, market_id)
        if not watched:
            return True  # New watch, send alert

        last_alerted = watched.last_alerted_at
        last_spread = watched.last_spread

        # No previous alert
        if last_alerted is None:
            return True

        # Check cooldown
        cooldown = timedelta(minutes=settings.cooldown_minutes)
        time_since_alert = datetime.utcnow() - last_alerted

        if time_since_alert >= cooldown:
            logger.debug(f"Cooldown passed ({time_since_alert} >= {cooldown})")
            return True

        # Check improvement
        if last_spread is not None:
            improvement = opportunity.implied_spread - last_spread
            if improvement >= settings.delta_improvement:
                logger.debug(
                    f"Spread improved by {improvement:.2%} >= {settings.delta_improvement:.2%}"
                )
                return True

        logger.debug(
            f"Alert suppressed: cooldown {time_since_alert} < {cooldown}, "
            f"improvement insufficient"
        )
        return False

    def _is_quiet_hours(self, settings: UserSettings) -> bool:
        """Check if current time is within quiet hours."""
        if settings.quiet_hours_start is None or settings.quiet_hours_end is None:
            return False

        try:
            tz = ZoneInfo(settings.timezone)
        except Exception:
            tz = ZoneInfo("UTC")

        now = datetime.now(tz)
        current_hour = now.hour

        start = settings.quiet_hours_start
        end = settings.quiet_hours_end

        if start <= end:
            # Normal range (e.g., 22 to 8 doesn't wrap)
            return start <= current_hour < end
        else:
            # Wrapping range (e.g., 22 to 8 wraps past midnight)
            return current_hour >= start or current_hour < end

    async def create_alert(
        self,
        user_id: int,
        opportunity: ArbitrageOpportunity,
        settings: Optional[UserSettings] = None,
    ) -> AlertMessage:
        """
        Create an alert message for an opportunity.

        Args:
            user_id: Telegram user ID
            opportunity: Detected opportunity
            settings: User settings

        Returns:
            AlertMessage ready for sending
        """
        if settings is None:
            settings = await self.db.get_user_settings(user_id)

        # Get previous state to determine if new
        watched = await self.db.get_watched_market(user_id, opportunity.market_id)
        is_new = watched is None or watched.last_alerted_at is None

        message = self._format_alert_message(opportunity, settings)

        return AlertMessage(
            user_id=user_id,
            market_id=opportunity.market_id,
            message=message,
            spread=opportunity.implied_spread,
            is_new_opportunity=is_new,
        )

    def _format_alert_message(
        self, opportunity: ArbitrageOpportunity, settings: UserSettings
    ) -> str:
        """Format the alert message for Telegram."""
        emoji = "\U0001F4B0" if opportunity.spread_percentage >= 5.0 else "\U0001F4C8"

        lines = [
            f"{emoji} **Arbitrage Alert**",
            "",
            f"**{opportunity.market_title}**",
            "",
            f"**Type:** Complete-set ({opportunity.opportunity_type})",
            f"**Time:** {opportunity.timestamp.strftime('%H:%M:%S UTC')}",
            "",
            "**Action:**",
        ]

        for op in opportunity.outcome_prices:
            if op.best_ask is not None:
                lines.append(f"  \U00002022 Buy {op.outcome_name} @ ${op.best_ask:.4f}")

        lines.extend(
            [
                "",
                f"**Implied Spread:** {opportunity.spread_percentage:.2f}%",
            ]
        )

        if opportunity.vwap_spread is not None and opportunity.target_size_usd:
            vwap_pct = opportunity.vwap_spread * 100
            lines.append(f"**VWAP Spread (${opportunity.target_size_usd:.0f}):** {vwap_pct:.2f}%")

        # Add data quality notes
        notes = []
        if opportunity.is_top_of_book_only:
            notes.append("Top-of-book only")
        if not opportunity.has_sufficient_liquidity:
            notes.append("Low liquidity")

        if notes:
            lines.append(f"\n_Note: {', '.join(notes)}_")

        lines.extend(
            [
                "",
                "_Fees not included. Prices may change._",
            ]
        )

        if opportunity.market_url:
            lines.append(f"\n[View Market]({opportunity.market_url})")

        return "\n".join(lines)

    async def record_alert(
        self, user_id: int, market_id: str, opportunity: ArbitrageOpportunity, message: str
    ) -> None:
        """
        Record that an alert was sent.

        Args:
            user_id: Telegram user ID
            market_id: Market identifier
            opportunity: The opportunity that was alerted
            message: The message that was sent
        """
        # Update watched market
        await self.db.update_market_alert(user_id, market_id, opportunity.implied_spread)

        # Add to alert history
        alert = AlertHistory(
            user_id=user_id,
            market_id=market_id,
            alert_type="arbitrage",
            spread=opportunity.implied_spread,
            message=message[:500],  # Truncate for storage
        )
        await self.db.add_alert(alert)

        logger.info(
            f"Recorded alert for user {user_id}, market {market_id}, "
            f"spread {opportunity.spread_percentage:.2f}%"
        )

    async def get_user_alert_summary(self, user_id: int, hours: int = 24) -> str:
        """
        Get a summary of recent alerts for a user.

        Args:
            user_id: Telegram user ID
            hours: Number of hours to look back

        Returns:
            Formatted summary string
        """
        alerts = await self.db.get_recent_alerts(user_id, limit=20)

        if not alerts:
            return "No recent alerts."

        # Filter to time window
        cutoff = datetime.utcnow() - timedelta(hours=hours)
        recent = [a for a in alerts if a.sent_at >= cutoff]

        if not recent:
            return f"No alerts in the last {hours} hours."

        lines = [f"**Recent Alerts (last {hours}h):**", ""]

        for alert in recent[:10]:
            time_str = alert.sent_at.strftime("%H:%M")
            spread_pct = alert.spread * 100
            lines.append(f"\U00002022 {time_str} - {alert.market_id[:20]}... ({spread_pct:.1f}%)")

        if len(recent) > 10:
            lines.append(f"\n_...and {len(recent) - 10} more_")

        return "\n".join(lines)
