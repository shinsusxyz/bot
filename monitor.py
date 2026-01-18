"""
Monitoring module for continuous market watching and arbitrage detection.

Handles:
- Async scheduling of market checks
- Order book-based arbitrage detection
- Alert generation with anti-spam controls
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional, Any

from polymarket_client import PolymarketClient, Market, MarketStatus
from storage import Storage, WatchedMarket, UserSettings, AlertRecord, get_storage

logger = logging.getLogger(__name__)


@dataclass
class ArbitrageOpportunity:
    """Detected arbitrage opportunity."""
    market_id: str
    market_title: str
    market_url: Optional[str]
    timestamp: datetime
    opportunity_type: str  # "binary" or "multi_outcome"

    # Prices used
    outcome_prices: dict[str, dict[str, Any]]  # outcome_id -> {name, best_ask, vwap_ask}

    # Calculated metrics
    total_ask_cost: float
    implied_spread: float  # 1.0 - total_ask_cost
    spread_pct: float

    # VWAP metrics
    vwap_total_cost: Optional[float] = None
    vwap_spread: Optional[float] = None
    target_usd: Optional[float] = None

    # Data quality
    is_top_of_book: bool = True


@dataclass
class AlertMessage:
    """Alert ready for sending."""
    user_id: int
    market_id: str
    message: str
    spread: float


class ArbitrageDetector:
    """Detects complete-set arbitrage opportunities."""

    def __init__(self, spread_threshold: float = 0.03, target_usd: float = 100.0):
        self.spread_threshold = spread_threshold
        self.target_usd = target_usd

    def detect(self, market: Market) -> Optional[ArbitrageOpportunity]:
        """
        Detect arbitrage opportunity in a market.

        Binary: spread = 1.0 - (YES_ask + NO_ask)
        Multi: spread = 1.0 - sum(all asks)

        Returns opportunity if spread >= threshold, None otherwise.
        """
        if not market.outcomes:
            return None

        outcome_prices: dict[str, dict[str, Any]] = {}
        total_ask = 0.0
        total_vwap = 0.0
        has_vwap = True
        is_top_of_book = True

        for outcome in market.outcomes:
            best_ask: Optional[float] = None
            vwap_ask: Optional[float] = None

            if outcome.order_book:
                best_ask = outcome.order_book.best_ask
                vwap_ask = outcome.order_book.vwap_ask(self.target_usd)
                if vwap_ask and vwap_ask != best_ask:
                    is_top_of_book = False
            else:
                # Fall back to market price as proxy
                best_ask = outcome.price

            if best_ask is None:
                return None  # Can't calculate without price

            outcome_prices[outcome.outcome_id] = {
                "name": outcome.name,
                "best_ask": best_ask,
                "vwap_ask": vwap_ask,
            }

            total_ask += best_ask
            if vwap_ask is not None:
                total_vwap += vwap_ask
            else:
                has_vwap = False

        implied_spread = 1.0 - total_ask
        spread_pct = implied_spread * 100

        # Check threshold
        if implied_spread < self.spread_threshold:
            return None

        vwap_spread = (1.0 - total_vwap) if has_vwap else None

        return ArbitrageOpportunity(
            market_id=market.market_id,
            market_title=market.title,
            market_url=market.url,
            timestamp=datetime.utcnow(),
            opportunity_type="binary" if market.is_binary else "multi_outcome",
            outcome_prices=outcome_prices,
            total_ask_cost=total_ask,
            implied_spread=implied_spread,
            spread_pct=spread_pct,
            vwap_total_cost=total_vwap if has_vwap else None,
            vwap_spread=vwap_spread,
            target_usd=self.target_usd if has_vwap else None,
            is_top_of_book=is_top_of_book,
        )

    def format_alert(self, opportunity: ArbitrageOpportunity) -> str:
        """Format opportunity as alert message."""
        lines = [
            "**Arbitrage Alert**",
            "",
            f"**{opportunity.market_title}**",
            f"Retrieved: {opportunity.timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')}",
            "",
            f"**Type:** Complete-set ({opportunity.opportunity_type})",
            "",
            "**Action:**",
        ]

        for oid, data in opportunity.outcome_prices.items():
            name = data["name"]
            ask = data["best_ask"]
            lines.append(f"  Buy {name} @ ${ask:.4f}")

        lines.extend([
            "",
            f"**Implied Spread:** {opportunity.spread_pct:.2f}%",
        ])

        if opportunity.vwap_spread is not None:
            vwap_pct = opportunity.vwap_spread * 100
            lines.append(f"**VWAP Spread (${opportunity.target_usd:.0f}):** {vwap_pct:.2f}%")

        basis = "top-of-book" if opportunity.is_top_of_book else f"VWAP for ${opportunity.target_usd:.0f}"
        lines.extend([
            "",
            f"_Based on {basis} prices_",
            "_Before fees/slippage. Prices may change._",
        ])

        if opportunity.market_url:
            lines.append(f"\n[View Market]({opportunity.market_url})")

        return "\n".join(lines)


class AlertManager:
    """Manages alert generation with anti-spam controls."""

    def __init__(self, storage: Storage):
        self.storage = storage

    async def should_alert(
        self,
        user_id: int,
        market_id: str,
        opportunity: ArbitrageOpportunity,
        settings: UserSettings,
    ) -> bool:
        """
        Check if an alert should be sent based on anti-spam rules.

        Rules:
        1. Spread must exceed threshold
        2. Either no previous alert, or improvement >= delta, or cooldown passed
        3. Not during quiet hours
        """
        # Check quiet hours
        if settings.quiet_hours_enabled and settings.quiet_hours_start is not None:
            now = datetime.utcnow()
            hour = now.hour
            start = settings.quiet_hours_start
            end = settings.quiet_hours_end or 8

            if start <= end:
                if start <= hour < end:
                    return False
            else:  # Wraps midnight
                if hour >= start or hour < end:
                    return False

        # Get last alert
        watch = await self.storage.get_watched_market(user_id, market_id)
        if not watch:
            return True  # New watch

        if watch.last_alerted_at is None:
            return True  # First alert

        # Check cooldown
        cooldown = timedelta(minutes=settings.cooldown_minutes)
        if datetime.utcnow() - watch.last_alerted_at >= cooldown:
            return True

        # Check improvement
        if watch.last_spread is not None:
            improvement = opportunity.implied_spread - watch.last_spread
            if improvement >= settings.delta_improvement:
                return True

        return False

    async def record_alert(
        self,
        user_id: int,
        market_id: str,
        opportunity: ArbitrageOpportunity,
        message: str,
    ) -> None:
        """Record that an alert was sent."""
        await self.storage.update_market_alert(user_id, market_id, opportunity.implied_spread)

        alert = AlertRecord(
            user_id=user_id,
            market_id=market_id,
            spread=opportunity.implied_spread,
            message=message[:500],
        )
        await self.storage.add_alert(alert)


class MonitoringScheduler:
    """
    Async scheduler for continuous market monitoring.

    Polls watched markets and triggers alerts when arbitrage detected.
    """

    def __init__(
        self,
        storage: Storage,
        alert_callback: Callable[[AlertMessage], Any],
        resolved_callback: Optional[Callable[[int, str, str], Any]] = None,
    ):
        self.storage = storage
        self.alert_callback = alert_callback
        self.resolved_callback = resolved_callback

        self.alert_manager = AlertManager(storage)
        self._running = False
        self._tasks: dict[str, asyncio.Task] = {}
        self._main_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        """Start the monitoring scheduler."""
        if self._running:
            logger.warning("Scheduler already running")
            return

        self._running = True
        self._main_task = asyncio.create_task(self._run_loop())
        logger.info("Monitoring scheduler started")

    async def stop(self) -> None:
        """Stop the monitoring scheduler."""
        self._running = False

        for task_id, task in self._tasks.items():
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._tasks.clear()

        if self._main_task and not self._main_task.done():
            self._main_task.cancel()
            try:
                await self._main_task
            except asyncio.CancelledError:
                pass

        logger.info("Monitoring scheduler stopped")

    async def _run_loop(self) -> None:
        """Main scheduler loop."""
        logger.info("Scheduler loop started")

        while self._running:
            try:
                watches = await self.storage.get_all_active_watches()
                logger.debug(f"Found {len(watches)} active watches")

                for watch in watches:
                    task_id = f"{watch.user_id}_{watch.market_id}"
                    if task_id not in self._tasks or self._tasks[task_id].done():
                        self._tasks[task_id] = asyncio.create_task(
                            self._monitor_market(watch)
                        )

                # Clean up done tasks
                done = [k for k, v in self._tasks.items() if v.done()]
                for task_id in done:
                    del self._tasks[task_id]

                await asyncio.sleep(10)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Scheduler error: {e}", exc_info=True)
                await asyncio.sleep(30)

    async def _monitor_market(self, watch: WatchedMarket) -> None:
        """Monitor a single market."""
        try:
            logger.debug(f"Checking market {watch.market_id} for user {watch.user_id}")

            client = PolymarketClient()
            try:
                market = await client.fetch_market_with_order_book(watch.market_url)
            finally:
                await client.close()

            # Check if resolved
            if market.status == MarketStatus.RESOLVED:
                logger.info(f"Market {watch.market_id} has resolved")
                user_ids = await self.storage.mark_market_resolved(watch.market_id)
                if self.resolved_callback:
                    for uid in user_ids:
                        await self.resolved_callback(uid, watch.market_id, market.title)
                return

            # Detect arbitrage
            detector = ArbitrageDetector(
                spread_threshold=watch.spread_threshold,
                target_usd=watch.target_usd,
            )
            opportunity = detector.detect(market)

            # Update check timestamp
            outcome_data = {
                o.outcome_id: {"price": o.price, "name": o.name}
                for o in market.outcomes
            }
            spread = opportunity.implied_spread if opportunity else None
            await self.storage.update_market_check(
                watch.user_id, watch.market_id, spread, outcome_data
            )

            # Check if alert should be sent
            if opportunity:
                settings = await self.storage.get_user_settings(watch.user_id)
                should_alert = await self.alert_manager.should_alert(
                    watch.user_id, watch.market_id, opportunity, settings
                )

                if should_alert:
                    message = detector.format_alert(opportunity)
                    alert = AlertMessage(
                        user_id=watch.user_id,
                        market_id=watch.market_id,
                        message=message,
                        spread=opportunity.implied_spread,
                    )
                    await self.alert_callback(alert)
                    await self.alert_manager.record_alert(
                        watch.user_id, watch.market_id, opportunity, message
                    )
                    logger.info(
                        f"Alert sent: market={watch.market_id}, "
                        f"spread={opportunity.spread_pct:.2f}%"
                    )

            # Wait for next poll
            await asyncio.sleep(watch.poll_interval_seconds)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"Error monitoring {watch.market_id}: {e}", exc_info=True)
            await asyncio.sleep(watch.poll_interval_seconds * 2)  # Backoff on error
