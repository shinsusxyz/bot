"""Monitoring scheduler for continuous market watching."""

import asyncio
import logging
from datetime import datetime
from typing import Callable, Optional, Any

from src.config import get_settings
from src.database.models import Database, WatchedMarket
from src.monitoring.arbitrage import ArbitrageDetector, ArbitrageOpportunity
from src.monitoring.alerts import AlertManager, AlertMessage
from src.polymarket.client import PolymarketClient, PolymarketAPIError
from src.polymarket.models import MarketStatus

logger = logging.getLogger(__name__)


class MonitoringScheduler:
    """
    Async scheduler for continuous market monitoring.

    Polls watched markets and triggers alerts when arbitrage
    opportunities are detected.
    """

    def __init__(
        self,
        db: Database,
        polymarket_client: PolymarketClient,
        alert_callback: Callable[[AlertMessage], Any],
        market_resolved_callback: Optional[Callable[[int, str, str], Any]] = None,
    ):
        """
        Initialize the monitoring scheduler.

        Args:
            db: Database instance
            polymarket_client: Polymarket API client
            alert_callback: Async function to call when sending alerts
            market_resolved_callback: Optional callback when market resolves
                                     (user_id, market_id, market_title)
        """
        self.db = db
        self.client = polymarket_client
        self.alert_callback = alert_callback
        self.resolved_callback = market_resolved_callback

        self.alert_manager = AlertManager(db)
        self._running = False
        self._tasks: dict[str, asyncio.Task] = {}
        self._main_task: Optional[asyncio.Task] = None

        settings = get_settings()
        self.default_interval = settings.default_poll_interval_seconds
        self.default_threshold = settings.default_spread_threshold
        self.default_target_usd = settings.default_target_usd

    async def start(self) -> None:
        """Start the monitoring scheduler."""
        if self._running:
            logger.warning("Scheduler already running")
            return

        self._running = True
        self._main_task = asyncio.create_task(self._run_scheduler())
        logger.info("Monitoring scheduler started")

    async def stop(self) -> None:
        """Stop the monitoring scheduler."""
        self._running = False

        # Cancel all monitoring tasks
        for task_id, task in self._tasks.items():
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._tasks.clear()

        # Cancel main task
        if self._main_task and not self._main_task.done():
            self._main_task.cancel()
            try:
                await self._main_task
            except asyncio.CancelledError:
                pass

        logger.info("Monitoring scheduler stopped")

    async def _run_scheduler(self) -> None:
        """Main scheduler loop."""
        logger.info("Scheduler loop started")

        while self._running:
            try:
                # Get all active watches
                watches = await self.db.get_all_active_watches()
                logger.debug(f"Found {len(watches)} active watches")

                # Schedule monitoring for each
                for watch in watches:
                    task_id = f"{watch.user_id}_{watch.market_id}"
                    if task_id not in self._tasks or self._tasks[task_id].done():
                        self._tasks[task_id] = asyncio.create_task(
                            self._monitor_market(watch)
                        )

                # Clean up completed tasks
                done_tasks = [k for k, v in self._tasks.items() if v.done()]
                for task_id in done_tasks:
                    del self._tasks[task_id]

                # Sleep before next scheduling check
                await asyncio.sleep(10)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Scheduler error: {e}", exc_info=True)
                await asyncio.sleep(30)

    async def _monitor_market(self, watch: WatchedMarket) -> None:
        """
        Monitor a single market.

        Args:
            watch: WatchedMarket configuration
        """
        try:
            logger.debug(f"Checking market {watch.market_id} for user {watch.user_id}")

            # Fetch market with order book
            market = await self.client.fetch_market_with_order_book(watch.market_url)

            # Check if market has resolved
            if market.status == MarketStatus.RESOLVED:
                logger.info(f"Market {watch.market_id} has resolved")
                await self.db.market_resolved(watch.market_id)
                if self.resolved_callback:
                    await self.resolved_callback(
                        watch.user_id, watch.market_id, market.title
                    )
                return

            # Create snapshot for arbitrage detection
            snapshot = await self.client.create_market_snapshot(
                market, watch.target_usd
            )

            # Detect arbitrage
            detector = ArbitrageDetector(
                spread_threshold=watch.spread_threshold,
                target_usd=watch.target_usd,
            )
            opportunity = detector.detect_opportunity(market, snapshot)

            # Update database with latest check
            outcome_data = {
                o.outcome_id: {"price": o.price, "name": o.name}
                for o in market.outcomes
            }
            spread = opportunity.implied_spread if opportunity else None
            await self.db.update_market_check(
                watch.user_id, watch.market_id, spread, outcome_data
            )

            # Check if alert should be sent
            if opportunity:
                settings = await self.db.get_user_settings(watch.user_id)
                should_alert = await self.alert_manager.should_send_alert(
                    watch.user_id, watch.market_id, opportunity, settings
                )

                if should_alert:
                    alert = await self.alert_manager.create_alert(
                        watch.user_id, opportunity, settings
                    )
                    await self.alert_callback(alert)
                    await self.alert_manager.record_alert(
                        watch.user_id, watch.market_id, opportunity, alert.message
                    )
                    logger.info(
                        f"Alert sent for market {watch.market_id}: "
                        f"{opportunity.spread_percentage:.2f}%"
                    )

            # Wait for next poll
            await asyncio.sleep(watch.poll_interval_seconds)

        except PolymarketAPIError as e:
            logger.warning(f"API error monitoring {watch.market_id}: {e}")
            await asyncio.sleep(watch.poll_interval_seconds * 2)  # Backoff on error

        except asyncio.CancelledError:
            raise

        except Exception as e:
            logger.error(
                f"Error monitoring market {watch.market_id}: {e}", exc_info=True
            )
            await asyncio.sleep(watch.poll_interval_seconds * 2)

    async def add_watch(
        self,
        user_id: int,
        market_url: str,
        poll_interval: Optional[int] = None,
        spread_threshold: Optional[float] = None,
        target_usd: Optional[float] = None,
    ) -> WatchedMarket:
        """
        Add a new market watch.

        Args:
            user_id: Telegram user ID
            market_url: Polymarket URL
            poll_interval: Custom poll interval (seconds)
            spread_threshold: Custom spread threshold
            target_usd: Custom target USD for VWAP

        Returns:
            Created WatchedMarket
        """
        # Fetch market to validate and get details
        market = await self.client.fetch_market_by_url(market_url)

        # Get user settings for defaults
        settings = await self.db.get_user_settings(user_id)

        watch = WatchedMarket(
            user_id=user_id,
            market_id=market.market_id,
            market_url=market_url,
            market_title=market.title,
            poll_interval_seconds=poll_interval or self.default_interval,
            spread_threshold=spread_threshold or settings.spread_threshold,
            target_usd=target_usd or settings.target_usd,
        )

        await self.db.add_watched_market(watch)
        logger.info(f"Added watch for user {user_id}: {market.title}")

        return watch

    async def remove_watch(self, user_id: int, market_id: str) -> bool:
        """
        Remove a market watch.

        Args:
            user_id: Telegram user ID
            market_id: Market identifier

        Returns:
            True if removed, False if not found
        """
        # Cancel any running task
        task_id = f"{user_id}_{market_id}"
        if task_id in self._tasks:
            self._tasks[task_id].cancel()
            try:
                await self._tasks[task_id]
            except asyncio.CancelledError:
                pass
            del self._tasks[task_id]

        result = await self.db.remove_watched_market(user_id, market_id)
        if result:
            logger.info(f"Removed watch for user {user_id}: {market_id}")
        return result

    async def get_watchlist(self, user_id: int) -> list[WatchedMarket]:
        """Get all watched markets for a user."""
        return await self.db.get_watched_markets(user_id)

    async def force_check(self, user_id: int, market_id: str) -> Optional[ArbitrageOpportunity]:
        """
        Force an immediate check of a market.

        Args:
            user_id: Telegram user ID
            market_id: Market identifier

        Returns:
            ArbitrageOpportunity if detected, None otherwise
        """
        watch = await self.db.get_watched_market(user_id, market_id)
        if not watch:
            return None

        market = await self.client.fetch_market_with_order_book(watch.market_url)
        snapshot = await self.client.create_market_snapshot(market, watch.target_usd)

        detector = ArbitrageDetector(
            spread_threshold=watch.spread_threshold,
            target_usd=watch.target_usd,
        )
        return detector.detect_opportunity(market, snapshot)
