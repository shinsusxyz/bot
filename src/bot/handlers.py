"""Telegram bot command and message handlers."""

import logging
from datetime import datetime
from typing import Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message
from aiogram.enums import ParseMode

from src.bot.keyboards import Keyboards
from src.config import get_settings
from src.database.models import Database, get_database
from src.llm.client import LLMClient, get_llm_client
from src.monitoring.alerts import AlertMessage
from src.monitoring.arbitrage import ArbitrageDetector
from src.monitoring.scheduler import MonitoringScheduler
from src.polymarket.client import PolymarketClient, PolymarketAPIError
from src.polymarket.parser import PolymarketURLParser
from src.prompts.builder import PromptBuilder

logger = logging.getLogger(__name__)

router = Router()

# Store for pending market data (simple in-memory cache)
_pending_markets: dict[str, dict] = {}


def _truncate_message(text: str, max_length: int = 4096) -> str:
    """Truncate message to Telegram's limit."""
    if len(text) <= max_length:
        return text
    return text[: max_length - 100] + "\n\n_... (message truncated)_"


def _escape_markdown(text: str) -> str:
    """Escape special characters for Markdown V2."""
    # For regular markdown, we mainly need to handle backticks and underscores carefully
    return text


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    """Handle /start command."""
    welcome = """**Polymarket Analysis Bot**

I help you analyze Polymarket prediction markets using LLM-powered analysis.

**Commands:**
/analyze `<url>` - Analyze a Polymarket link
/watch `<url>` - Watch a market for arbitrage
/unwatch `<market_id>` - Stop watching a market
/watchlist - View your watched markets
/settings - Configure alert settings
/help - Show detailed help

**Quick Start:**
Just send me a Polymarket link and I'll fetch the market data and offer analysis options.

_Send a Polymarket URL to get started!_"""

    await message.answer(welcome, parse_mode=ParseMode.MARKDOWN)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    """Handle /help command."""
    help_text = """**Polymarket Analysis Bot - Help**

**Supported URL Formats:**
- `polymarket.com/event/{event-slug}`
- `polymarket.com/event/{event}/{market}`
- `polymarket.com/market/{market-slug}`
- URLs with tracking parameters

**Commands:**

`/analyze <url>` - Analyze a market
  Options: Quick Analysis, Deep Research, or get prompts only

`/watch <url>` - Monitor for arbitrage
  Continuously checks for spread opportunities

`/unwatch <market_id>` - Stop watching
  Use market ID from /watchlist

`/watchlist` - View watched markets
  Shows all active monitors with last spread

`/settings` - Configure alerts
  - Spread threshold (default 3%)
  - Target USD for VWAP (default $100)
  - Alert cooldown (default 30 min)
  - Quiet hours

`/status` - Bot status and stats

**Arbitrage Detection:**
Monitors complete-set arbitrage where buying all outcomes costs less than $1.00 (minus fees).

**Example:**
```
/analyze https://polymarket.com/event/...
```

**Note:** Analysis uses LLM (configurable). Ensure API keys are set."""

    await message.answer(help_text, parse_mode=ParseMode.MARKDOWN)


@router.message(Command("analyze"))
async def cmd_analyze(message: Message) -> None:
    """Handle /analyze command."""
    if not message.text:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer(
            "Please provide a Polymarket URL.\n"
            "Example: `/analyze https://polymarket.com/event/...`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    url = parts[1].strip()
    await _process_market_url(message, url)


@router.message(Command("watch"))
async def cmd_watch(message: Message, scheduler: MonitoringScheduler) -> None:
    """Handle /watch command."""
    if not message.text or not message.from_user:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer(
            "Please provide a Polymarket URL.\n"
            "Example: `/watch https://polymarket.com/event/...`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    url = parts[1].strip()
    user_id = message.from_user.id

    # Validate URL
    parsed = PolymarketURLParser.parse(url)
    if not parsed.is_valid:
        await message.answer(f"Invalid Polymarket URL: {parsed.error_message}")
        return

    await message.answer("Adding market to watchlist...")

    try:
        watch = await scheduler.add_watch(user_id, url)
        await message.answer(
            f"Now watching: **{watch.market_title}**\n\n"
            f"Spread threshold: {watch.spread_threshold:.1%}\n"
            f"Poll interval: {watch.poll_interval_seconds}s\n"
            f"Target USD: ${watch.target_usd:.0f}\n\n"
            "You'll receive alerts when arbitrage opportunities are detected.",
            parse_mode=ParseMode.MARKDOWN,
        )
    except PolymarketAPIError as e:
        await message.answer(f"Error adding watch: {e}")
    except Exception as e:
        logger.error(f"Error in /watch: {e}", exc_info=True)
        await message.answer("An error occurred. Please try again.")


@router.message(Command("unwatch"))
async def cmd_unwatch(message: Message, scheduler: MonitoringScheduler) -> None:
    """Handle /unwatch command."""
    if not message.text or not message.from_user:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer(
            "Please provide a market ID.\n"
            "Use `/watchlist` to see your watched markets.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    market_id = parts[1].strip()
    user_id = message.from_user.id

    success = await scheduler.remove_watch(user_id, market_id)
    if success:
        await message.answer(f"Stopped watching market: `{market_id}`", parse_mode=ParseMode.MARKDOWN)
    else:
        await message.answer("Market not found in your watchlist.")


@router.message(Command("watchlist"))
async def cmd_watchlist(message: Message, scheduler: MonitoringScheduler) -> None:
    """Handle /watchlist command."""
    if not message.from_user:
        return

    user_id = message.from_user.id
    watches = await scheduler.get_watchlist(user_id)

    if not watches:
        await message.answer(
            "No markets in your watchlist.\n"
            "Use `/watch <url>` to start monitoring a market.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    lines = ["**Your Watchlist:**", ""]

    for watch in watches:
        title_short = (
            watch.market_title[:40] + "..."
            if len(watch.market_title) > 40
            else watch.market_title
        )
        spread_str = (
            f"{watch.last_spread:.1%}" if watch.last_spread is not None else "N/A"
        )
        checked_str = (
            watch.last_checked_at.strftime("%H:%M")
            if watch.last_checked_at
            else "Never"
        )

        lines.append(f"**{title_short}**")
        lines.append(f"  ID: `{watch.market_id}`")
        lines.append(f"  Last spread: {spread_str} | Checked: {checked_str}")
        lines.append("")

    lines.append("_Use `/unwatch <market_id>` to stop watching_")

    await message.answer("\n".join(lines), parse_mode=ParseMode.MARKDOWN)


@router.message(Command("settings"))
async def cmd_settings(message: Message) -> None:
    """Handle /settings command."""
    if not message.from_user:
        return

    user_id = message.from_user.id
    db = await get_database()
    settings = await db.get_user_settings(user_id)

    text = f"""**Your Settings:**

**Spread Threshold:** {settings.spread_threshold:.1%}
**Target USD:** ${settings.target_usd:.0f}
**Cooldown:** {settings.cooldown_minutes} minutes
**Delta Improvement:** {settings.delta_improvement:.2%}
**Quiet Hours:** {_format_quiet_hours(settings.quiet_hours_start, settings.quiet_hours_end)}
**Timezone:** {settings.timezone}

Select a setting to change:"""

    await message.answer(text, parse_mode=ParseMode.MARKDOWN, reply_markup=Keyboards.settings_menu())


def _format_quiet_hours(start: Optional[int], end: Optional[int]) -> str:
    """Format quiet hours for display."""
    if start is None or end is None:
        return "Disabled"
    return f"{start:02d}:00 - {end:02d}:00"


@router.message(Command("status"))
async def cmd_status(message: Message, scheduler: MonitoringScheduler) -> None:
    """Handle /status command."""
    if not message.from_user:
        return

    user_id = message.from_user.id
    watches = await scheduler.get_watchlist(user_id)

    status_text = f"""**Bot Status**

**Your Stats:**
- Watched markets: {len(watches)}
- Active monitoring: {"Yes" if scheduler._running else "No"}

**System:**
- Retrieved at: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}

_Bot is operational._"""

    await message.answer(status_text, parse_mode=ParseMode.MARKDOWN)


@router.message(F.text)
async def handle_text(message: Message) -> None:
    """Handle plain text messages (check for URLs)."""
    if not message.text:
        return

    # Check if message contains a Polymarket URL
    urls = PolymarketURLParser.extract_all_urls(message.text)
    valid_urls = [u for u in urls if u.is_valid]

    if valid_urls:
        # Process the first valid URL
        await _process_market_url(message, valid_urls[0].original_url)
    else:
        await message.answer(
            "I didn't recognize a Polymarket URL in your message.\n"
            "Send a valid Polymarket link or use `/help` for commands.",
            parse_mode=ParseMode.MARKDOWN,
        )


async def _process_market_url(message: Message, url: str) -> None:
    """Process a Polymarket URL and show options."""
    # Validate URL
    parsed = PolymarketURLParser.parse(url)
    if not parsed.is_valid:
        await message.answer(f"Invalid URL: {parsed.error_message}")
        return

    await message.answer("Fetching market data...")

    try:
        client = PolymarketClient()
        market = await client.fetch_market_by_url(url)
        await client.close()

        # Store market data for callbacks
        _pending_markets[market.market_id] = {
            "market": market,
            "url": url,
            "timestamp": datetime.utcnow(),
        }

        # Build summary
        summary = PromptBuilder.build_prompts(market).market_summary

        # Show summary with options
        await message.answer(
            summary,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.analysis_options(market.market_id),
        )

    except PolymarketAPIError as e:
        await message.answer(f"Error fetching market: {e}")
    except Exception as e:
        logger.error(f"Error processing URL: {e}", exc_info=True)
        await message.answer("An error occurred while fetching market data.")


@router.callback_query(F.data.startswith("analyze:"))
async def callback_analyze(callback: CallbackQuery) -> None:
    """Handle analysis type selection."""
    if not callback.data or not callback.message:
        return

    parts = callback.data.split(":")
    if len(parts) < 3:
        await callback.answer("Invalid callback data")
        return

    mode = parts[1]  # "quick" or "deep"
    market_id = parts[2]

    # Get cached market data
    cached = _pending_markets.get(market_id)
    if not cached:
        await callback.answer("Market data expired. Please send the URL again.")
        return

    market = cached["market"]
    await callback.answer(f"Generating {mode} analysis...")

    # Update message to show we're processing
    await callback.message.edit_text(
        f"Generating {mode} analysis for **{market.title}**...\n\n"
        "_This may take a minute..._",
        parse_mode=ParseMode.MARKDOWN,
    )

    try:
        llm = get_llm_client()
        response = await llm.analyze_market(
            market, mode="standard" if mode == "quick" else "deep"
        )

        if not response.is_success:
            await callback.message.edit_text(
                f"Analysis failed: {response.error}\n\n"
                "You can still get the prompts to use with your own LLM.",
                reply_markup=Keyboards.analysis_options(market_id),
            )
            return

        # Send TL;DR first
        if response.tldr_text:
            tldr_msg = f"**TL;DR - {market.title}**\n\n{response.tldr_text}"
            await callback.message.answer(
                _truncate_message(tldr_msg), parse_mode=ParseMode.MARKDOWN
            )

        # Send full analysis (may need to split)
        full_msg = f"**Full Analysis**\n\n{response.full_text}"
        full_msg = _truncate_message(full_msg)

        await callback.message.answer(full_msg, parse_mode=ParseMode.MARKDOWN)

        # Update original message
        await callback.message.edit_text(
            f"Analysis complete for **{market.title}**\n\n"
            f"Model: {response.model}\n"
            f"Tokens: {response.total_tokens}",
            parse_mode=ParseMode.MARKDOWN,
        )

    except Exception as e:
        logger.error(f"Analysis error: {e}", exc_info=True)
        await callback.message.edit_text(
            "An error occurred during analysis.\n\n"
            "You can still get the prompts to use with your own LLM.",
            reply_markup=Keyboards.analysis_options(market_id),
        )


@router.callback_query(F.data.startswith("prompts:"))
async def callback_prompts(callback: CallbackQuery) -> None:
    """Handle prompts-only request."""
    if not callback.data or not callback.message:
        return

    market_id = callback.data.split(":")[1]
    cached = _pending_markets.get(market_id)

    if not cached:
        await callback.answer("Market data expired. Please send the URL again.")
        return

    market = cached["market"]
    await callback.answer("Generating prompts...")

    prompts = PromptBuilder.build_prompts(market)

    # Send standard prompt
    std_msg = f"**Standard Analysis Prompt**\n\n```\n{prompts.standard_prompt[:3500]}\n```"
    await callback.message.answer(_truncate_message(std_msg), parse_mode=ParseMode.MARKDOWN)

    # Send deep research prompt
    deep_msg = f"**Deep Research Prompt**\n\n```\n{prompts.deep_research_prompt[:3500]}\n```"
    await callback.message.answer(_truncate_message(deep_msg), parse_mode=ParseMode.MARKDOWN)

    await callback.message.edit_text(
        f"Prompts generated for **{market.title}**\n\n"
        "_Copy and paste into your preferred LLM._",
        parse_mode=ParseMode.MARKDOWN,
    )


@router.callback_query(F.data.startswith("watch:"))
async def callback_watch(callback: CallbackQuery, scheduler: MonitoringScheduler) -> None:
    """Handle watch-related callbacks."""
    if not callback.data or not callback.message or not callback.from_user:
        return

    parts = callback.data.split(":")
    if len(parts) < 2:
        await callback.answer("Invalid callback")
        return

    action = parts[1] if len(parts) > 2 else "menu"
    market_id = parts[2] if len(parts) > 2 else parts[1]

    cached = _pending_markets.get(market_id)
    if not cached:
        await callback.answer("Market data expired. Please send the URL again.")
        return

    market = cached["market"]
    url = cached["url"]
    user_id = callback.from_user.id

    if action == "menu" or len(parts) == 2:
        # Show watch options
        await callback.message.edit_text(
            f"**Watch: {market.title}**\n\n"
            "Start monitoring this market for arbitrage opportunities?",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.watch_options(market_id),
        )

    elif action == "start":
        await callback.answer("Starting watch...")
        try:
            watch = await scheduler.add_watch(user_id, url)
            await callback.message.edit_text(
                f"Now watching: **{watch.market_title}**\n\n"
                f"Threshold: {watch.spread_threshold:.1%}\n"
                f"Interval: {watch.poll_interval_seconds}s\n\n"
                "_You'll receive alerts for arbitrage opportunities._",
                parse_mode=ParseMode.MARKDOWN,
            )
        except Exception as e:
            await callback.message.edit_text(f"Error: {e}")


@router.callback_query(F.data.startswith("check:"))
async def callback_check(callback: CallbackQuery, scheduler: MonitoringScheduler) -> None:
    """Handle force check callback."""
    if not callback.data or not callback.message or not callback.from_user:
        return

    market_id = callback.data.split(":")[1]
    user_id = callback.from_user.id

    await callback.answer("Checking market...")

    try:
        opportunity = await scheduler.force_check(user_id, market_id)

        if opportunity:
            detector = ArbitrageDetector()
            msg = detector.format_opportunity(opportunity)
            await callback.message.answer(msg, parse_mode=ParseMode.MARKDOWN)
        else:
            await callback.message.answer(
                "No arbitrage opportunity detected at current prices."
            )

    except Exception as e:
        logger.error(f"Force check error: {e}", exc_info=True)
        await callback.message.answer(f"Error checking market: {e}")


@router.callback_query(F.data.startswith("unwatch:"))
async def callback_unwatch(callback: CallbackQuery, scheduler: MonitoringScheduler) -> None:
    """Handle unwatch callbacks."""
    if not callback.data or not callback.message or not callback.from_user:
        return

    parts = callback.data.split(":")
    if len(parts) < 2:
        return

    action = parts[1] if len(parts) > 2 else "menu"
    market_id = parts[-1]
    user_id = callback.from_user.id

    if action == "confirm":
        success = await scheduler.remove_watch(user_id, market_id)
        if success:
            await callback.message.edit_text(
                f"Stopped watching market `{market_id}`",
                parse_mode=ParseMode.MARKDOWN,
            )
        else:
            await callback.answer("Market not found")
    else:
        await callback.message.edit_text(
            f"Stop watching market `{market_id}`?",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.confirm_unwatch(market_id),
        )


@router.callback_query(F.data.startswith("settings:"))
async def callback_settings(callback: CallbackQuery) -> None:
    """Handle settings callbacks."""
    if not callback.data or not callback.message:
        return

    setting = callback.data.split(":")[1]

    if setting == "threshold":
        await callback.message.edit_text(
            "**Spread Threshold**\n\n"
            "Minimum spread to trigger an alert.\n"
            "Lower = more alerts, higher = fewer but larger opportunities.",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.threshold_options(),
        )
    elif setting == "target":
        await callback.message.edit_text(
            "**Target USD**\n\n"
            "Position size for VWAP calculation.\n"
            "Larger sizes may have worse effective prices.",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.target_usd_options(),
        )
    elif setting == "cooldown":
        await callback.message.edit_text(
            "**Alert Cooldown**\n\n"
            "Minimum time between alerts for the same market.",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.cooldown_options(),
        )
    elif setting == "quiet":
        await callback.message.edit_text(
            "**Quiet Hours**\n\n"
            "To set quiet hours, send a message in format:\n"
            "`/quiet 22 8` (22:00 to 08:00)\n"
            "`/quiet off` to disable",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.back_to_menu(),
        )


@router.callback_query(F.data.startswith("set:"))
async def callback_set_setting(callback: CallbackQuery) -> None:
    """Handle setting value updates."""
    if not callback.data or not callback.message or not callback.from_user:
        return

    parts = callback.data.split(":")
    if len(parts) < 3:
        return

    setting = parts[1]
    value = parts[2]
    user_id = callback.from_user.id

    db = await get_database()
    settings = await db.get_user_settings(user_id)

    try:
        if setting == "threshold":
            settings.spread_threshold = float(value)
            msg = f"Spread threshold set to {float(value):.0%}"
        elif setting == "target":
            settings.target_usd = float(value)
            msg = f"Target USD set to ${float(value):.0f}"
        elif setting == "cooldown":
            settings.cooldown_minutes = int(value)
            msg = f"Cooldown set to {int(value)} minutes"
        else:
            await callback.answer("Unknown setting")
            return

        await db.save_user_settings(settings)
        await callback.answer(msg)
        await callback.message.edit_text(
            f"Setting updated: {msg}",
            reply_markup=Keyboards.back_to_menu(),
        )

    except ValueError:
        await callback.answer("Invalid value")


@router.callback_query(F.data == "cancel")
async def callback_cancel(callback: CallbackQuery) -> None:
    """Handle cancel callback."""
    if callback.message:
        await callback.message.edit_text("Cancelled.")
    await callback.answer()


@router.callback_query(F.data == "menu")
async def callback_menu(callback: CallbackQuery) -> None:
    """Return to settings menu."""
    if not callback.message or not callback.from_user:
        return

    # Regenerate settings display
    user_id = callback.from_user.id
    db = await get_database()
    settings = await db.get_user_settings(user_id)

    text = f"""**Your Settings:**

**Spread Threshold:** {settings.spread_threshold:.1%}
**Target USD:** ${settings.target_usd:.0f}
**Cooldown:** {settings.cooldown_minutes} minutes
**Delta Improvement:** {settings.delta_improvement:.2%}

Select a setting to change:"""

    await callback.message.edit_text(
        text, parse_mode=ParseMode.MARKDOWN, reply_markup=Keyboards.settings_menu()
    )


def setup_handlers(dp: Dispatcher, scheduler: MonitoringScheduler) -> None:
    """
    Set up all handlers on the dispatcher.

    Args:
        dp: Aiogram Dispatcher
        scheduler: Monitoring scheduler instance
    """
    # Include router
    dp.include_router(router)

    # Inject scheduler into handlers that need it
    # Using middleware would be cleaner but this works for simple cases

    # Store scheduler reference for handlers
    router["scheduler"] = scheduler
