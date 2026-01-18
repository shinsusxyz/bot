#!/usr/bin/env python3
"""
Polymarket Telegram Bot - Main Entry Point

Run with: python main.py
"""

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config import get_config
from storage import get_storage, close_storage
from monitor import MonitoringScheduler, AlertMessage
from ui import router

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

# Global instances
_bot: Bot | None = None
_scheduler: MonitoringScheduler | None = None


async def send_alert(alert: AlertMessage) -> None:
    """Send an arbitrage alert to a user."""
    global _bot
    if _bot is None:
        logger.error("Bot not initialized")
        return

    try:
        await _bot.send_message(
            chat_id=alert.user_id,
            text=alert.message,
            parse_mode=ParseMode.MARKDOWN,
            disable_web_page_preview=True,
        )
        logger.info(f"Alert sent to user {alert.user_id}: {alert.spread:.2%}")
    except Exception as e:
        logger.error(f"Failed to send alert: {e}")


async def notify_resolved(user_id: int, market_id: str, title: str) -> None:
    """Notify user that a market has resolved."""
    global _bot
    if _bot is None:
        return

    try:
        await _bot.send_message(
            chat_id=user_id,
            text=(
                f"**Market Resolved**\n\n"
                f"**{title}** has resolved and is no longer being monitored.\n\n"
                f"Market ID: `{market_id}`"
            ),
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as e:
        logger.error(f"Failed to notify resolution: {e}")


async def main() -> None:
    """Main entry point."""
    global _bot, _scheduler

    # Load config
    try:
        config = get_config()
    except ValueError as e:
        logger.error(f"Configuration error: {e}")
        sys.exit(1)

    # Set log level
    logging.getLogger().setLevel(config.log_level)

    logger.info("Starting Polymarket Telegram Bot...")

    # Initialize storage
    storage = await get_storage()

    # Initialize bot
    _bot = Bot(
        token=config.telegram_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.MARKDOWN),
    )

    # Initialize dispatcher with FSM storage
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    # Initialize monitoring scheduler
    _scheduler = MonitoringScheduler(
        storage=storage,
        alert_callback=send_alert,
        resolved_callback=notify_resolved,
    )

    try:
        # Start monitoring
        await _scheduler.start()
        logger.info("Monitoring scheduler started")

        # Start polling
        logger.info("Bot is running. Press Ctrl+C to stop.")
        await dp.start_polling(_bot)

    except asyncio.CancelledError:
        logger.info("Received shutdown signal")
    except Exception as e:
        logger.error(f"Bot error: {e}", exc_info=True)
        raise
    finally:
        logger.info("Shutting down...")

        if _scheduler:
            await _scheduler.stop()

        await close_storage()

        if _bot:
            await _bot.session.close()

        logger.info("Shutdown complete")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Stopped by user")
