"""Main entry point for the Polymarket Telegram Bot."""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from src.config import get_settings
from src.database.models import Database, get_database, close_database
from src.llm.client import close_llm_client
from src.monitoring.alerts import AlertMessage
from src.monitoring.scheduler import MonitoringScheduler
from src.polymarket.client import PolymarketClient

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


# Global instances
_bot: Bot | None = None
_scheduler: MonitoringScheduler | None = None


async def send_alert(alert: AlertMessage) -> None:
    """Send an alert message to a user."""
    global _bot
    if _bot is None:
        logger.error("Bot not initialized, cannot send alert")
        return

    try:
        await _bot.send_message(
            chat_id=alert.user_id,
            text=alert.message,
            parse_mode=ParseMode.MARKDOWN,
        )
        logger.info(f"Alert sent to user {alert.user_id}")
    except Exception as e:
        logger.error(f"Failed to send alert to {alert.user_id}: {e}")


async def notify_market_resolved(user_id: int, market_id: str, title: str) -> None:
    """Notify user that a market has resolved."""
    global _bot
    if _bot is None:
        return

    try:
        await _bot.send_message(
            chat_id=user_id,
            text=(
                f"**Market Resolved**\n\n"
                f"The market **{title}** has resolved and is no longer being monitored.\n\n"
                f"Market ID: `{market_id}`"
            ),
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as e:
        logger.error(f"Failed to notify user {user_id} of resolution: {e}")


async def set_bot_commands(bot: Bot) -> None:
    """Set bot commands for the menu."""
    commands = [
        BotCommand(command="start", description="Start the bot"),
        BotCommand(command="help", description="Show help message"),
        BotCommand(command="analyze", description="Analyze a Polymarket URL"),
        BotCommand(command="watch", description="Watch a market for arbitrage"),
        BotCommand(command="unwatch", description="Stop watching a market"),
        BotCommand(command="watchlist", description="View watched markets"),
        BotCommand(command="settings", description="Configure alert settings"),
        BotCommand(command="status", description="Bot status"),
    ]
    await bot.set_my_commands(commands)


async def create_dispatcher() -> tuple[Dispatcher, MonitoringScheduler]:
    """Create and configure the dispatcher with all handlers."""
    from src.bot.handlers import router

    dp = Dispatcher()

    # Initialize database
    db = await get_database()

    # Initialize Polymarket client
    polymarket_client = PolymarketClient()

    # Initialize scheduler
    scheduler = MonitoringScheduler(
        db=db,
        polymarket_client=polymarket_client,
        alert_callback=send_alert,
        market_resolved_callback=notify_market_resolved,
    )

    # Include router
    dp.include_router(router)

    # Add scheduler to router context for dependency injection
    dp["scheduler"] = scheduler

    return dp, scheduler


async def main() -> None:
    """Main entry point."""
    global _bot, _scheduler

    settings = get_settings()

    # Validate configuration
    try:
        settings.validate_llm_config()
    except ValueError as e:
        logger.warning(f"LLM config warning: {e}. Analysis features may be limited.")

    # Initialize bot
    _bot = Bot(
        token=settings.telegram_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.MARKDOWN),
    )

    # Create dispatcher and scheduler
    dp, _scheduler = await create_dispatcher()

    # Middleware to inject scheduler into handlers
    @dp.message.middleware()
    async def scheduler_middleware(handler, event, data):
        data["scheduler"] = _scheduler
        return await handler(event, data)

    @dp.callback_query.middleware()
    async def callback_scheduler_middleware(handler, event, data):
        data["scheduler"] = _scheduler
        return await handler(event, data)

    try:
        # Set bot commands
        await set_bot_commands(_bot)

        # Start monitoring scheduler
        await _scheduler.start()
        logger.info("Monitoring scheduler started")

        # Start polling
        logger.info("Starting bot polling...")
        await dp.start_polling(_bot)

    except asyncio.CancelledError:
        logger.info("Bot stopped by cancellation")
    except Exception as e:
        logger.error(f"Bot error: {e}", exc_info=True)
        raise
    finally:
        # Cleanup
        logger.info("Shutting down...")

        if _scheduler:
            await _scheduler.stop()

        await close_llm_client()
        await close_database()

        if _bot:
            await _bot.session.close()

        logger.info("Shutdown complete")


def run() -> None:
    """Run the bot (blocking)."""
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt")


if __name__ == "__main__":
    run()
