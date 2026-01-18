"""
UI module with inline keyboards and FSM for button-driven flows.

All user interactions are through inline buttons, not slash commands.
"""

import logging
from enum import Enum, auto
from typing import Optional, Any

from aiogram import Bot, Router, F
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.enums import ParseMode

from polymarket_client import Market, PolymarketClient, PolymarketURLParser
from prompt_builder import PromptBuilder, PromptProvider
from storage import Storage, WatchedMarket, get_storage

logger = logging.getLogger(__name__)

router = Router()

# In-memory cache for market data (simple cache)
_market_cache: dict[str, Market] = {}


def _truncate(text: str, max_len: int = 4096) -> str:
    """Truncate text to Telegram's limit."""
    if len(text) <= max_len:
        return text
    return text[: max_len - 50] + "\n\n_... (truncated)_"


# ==================== FSM States ====================

class BotStates(StatesGroup):
    """FSM states for conversation flows."""
    waiting_for_url = State()
    viewing_market = State()
    settings_menu = State()
    editing_threshold = State()
    editing_target_usd = State()
    editing_poll_interval = State()
    editing_cooldown = State()


# ==================== Keyboards ====================

class Keyboards:
    """Inline keyboard factory."""

    @staticmethod
    def main_menu() -> InlineKeyboardMarkup:
        """Main menu keyboard."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Analyze Market", callback_data="action:analyze")],
            [InlineKeyboardButton(text="My Watchlist", callback_data="action:watchlist")],
            [InlineKeyboardButton(text="Settings", callback_data="action:settings")],
            [InlineKeyboardButton(text="Help", callback_data="action:help")],
        ])

    @staticmethod
    def market_actions(market_id: str, is_watched: bool = False) -> InlineKeyboardMarkup:
        """Actions after market is parsed."""
        buttons = [
            [InlineKeyboardButton(text="Generate GPT Prompt", callback_data=f"prompt:gpt:{market_id}")],
            [InlineKeyboardButton(text="Generate Gemini Prompt", callback_data=f"prompt:gemini:{market_id}")],
            [InlineKeyboardButton(text="Generate Grok Prompt", callback_data=f"prompt:grok:{market_id}")],
            [InlineKeyboardButton(text="Generate All Prompts", callback_data=f"prompt:all:{market_id}")],
        ]

        if is_watched:
            buttons.append([InlineKeyboardButton(
                text="Remove from Watchlist",
                callback_data=f"watch:remove:{market_id}"
            )])
        else:
            buttons.append([InlineKeyboardButton(
                text="Add to Watchlist",
                callback_data=f"watch:add:{market_id}"
            )])

        buttons.append([InlineKeyboardButton(text="Back to Menu", callback_data="action:menu")])

        return InlineKeyboardMarkup(inline_keyboard=buttons)

    @staticmethod
    def prompt_type_selection(provider: str, market_id: str) -> InlineKeyboardMarkup:
        """Select standard or deep prompt."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="Standard Analysis",
                callback_data=f"generate:{provider}:standard:{market_id}"
            )],
            [InlineKeyboardButton(
                text="Deep Research",
                callback_data=f"generate:{provider}:deep:{market_id}"
            )],
            [InlineKeyboardButton(text="Back", callback_data=f"market:view:{market_id}")],
        ])

    @staticmethod
    def watchlist_item(market: WatchedMarket) -> InlineKeyboardMarkup:
        """Actions for a watchlist item."""
        market_id = market.market_id
        return InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="View Market", callback_data=f"market:fetch:{market.market_url[:50]}"),
                InlineKeyboardButton(text="Remove", callback_data=f"watch:remove:{market_id}"),
            ],
            [InlineKeyboardButton(text="Configure", callback_data=f"watch:config:{market_id}")],
        ])

    @staticmethod
    def watchlist_empty() -> InlineKeyboardMarkup:
        """Empty watchlist keyboard."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Analyze a Market", callback_data="action:analyze")],
            [InlineKeyboardButton(text="Back to Menu", callback_data="action:menu")],
        ])

    @staticmethod
    def settings_menu() -> InlineKeyboardMarkup:
        """Settings menu keyboard."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Spread Threshold", callback_data="settings:threshold")],
            [InlineKeyboardButton(text="Target USD (VWAP)", callback_data="settings:target_usd")],
            [InlineKeyboardButton(text="Poll Interval", callback_data="settings:poll_interval")],
            [InlineKeyboardButton(text="Alert Cooldown", callback_data="settings:cooldown")],
            [InlineKeyboardButton(text="Quiet Hours", callback_data="settings:quiet_hours")],
            [InlineKeyboardButton(text="Back to Menu", callback_data="action:menu")],
        ])

    @staticmethod
    def threshold_options() -> InlineKeyboardMarkup:
        """Spread threshold selection."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="1%", callback_data="set:threshold:0.01"),
                InlineKeyboardButton(text="2%", callback_data="set:threshold:0.02"),
                InlineKeyboardButton(text="3%", callback_data="set:threshold:0.03"),
            ],
            [
                InlineKeyboardButton(text="5%", callback_data="set:threshold:0.05"),
                InlineKeyboardButton(text="7%", callback_data="set:threshold:0.07"),
                InlineKeyboardButton(text="10%", callback_data="set:threshold:0.10"),
            ],
            [InlineKeyboardButton(text="Cancel", callback_data="action:settings")],
        ])

    @staticmethod
    def target_usd_options() -> InlineKeyboardMarkup:
        """Target USD selection."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="$50", callback_data="set:target_usd:50"),
                InlineKeyboardButton(text="$100", callback_data="set:target_usd:100"),
                InlineKeyboardButton(text="$250", callback_data="set:target_usd:250"),
            ],
            [
                InlineKeyboardButton(text="$500", callback_data="set:target_usd:500"),
                InlineKeyboardButton(text="$1000", callback_data="set:target_usd:1000"),
            ],
            [InlineKeyboardButton(text="Cancel", callback_data="action:settings")],
        ])

    @staticmethod
    def poll_interval_options() -> InlineKeyboardMarkup:
        """Poll interval selection."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="30s", callback_data="set:poll_interval:30"),
                InlineKeyboardButton(text="60s", callback_data="set:poll_interval:60"),
                InlineKeyboardButton(text="120s", callback_data="set:poll_interval:120"),
            ],
            [
                InlineKeyboardButton(text="5min", callback_data="set:poll_interval:300"),
                InlineKeyboardButton(text="10min", callback_data="set:poll_interval:600"),
            ],
            [InlineKeyboardButton(text="Cancel", callback_data="action:settings")],
        ])

    @staticmethod
    def cooldown_options() -> InlineKeyboardMarkup:
        """Cooldown selection."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="15 min", callback_data="set:cooldown:15"),
                InlineKeyboardButton(text="30 min", callback_data="set:cooldown:30"),
                InlineKeyboardButton(text="1 hour", callback_data="set:cooldown:60"),
            ],
            [
                InlineKeyboardButton(text="2 hours", callback_data="set:cooldown:120"),
                InlineKeyboardButton(text="4 hours", callback_data="set:cooldown:240"),
            ],
            [InlineKeyboardButton(text="Cancel", callback_data="action:settings")],
        ])

    @staticmethod
    def quiet_hours_options() -> InlineKeyboardMarkup:
        """Quiet hours toggle."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Enable (22:00-08:00)", callback_data="set:quiet:enable")],
            [InlineKeyboardButton(text="Disable", callback_data="set:quiet:disable")],
            [InlineKeyboardButton(text="Cancel", callback_data="action:settings")],
        ])

    @staticmethod
    def confirm_remove(market_id: str) -> InlineKeyboardMarkup:
        """Confirm removal from watchlist."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="Yes, Remove", callback_data=f"watch:confirm_remove:{market_id}"),
                InlineKeyboardButton(text="Cancel", callback_data="action:watchlist"),
            ],
        ])

    @staticmethod
    def back_to_market(market_id: str) -> InlineKeyboardMarkup:
        """Back to market view."""
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Back to Market", callback_data=f"market:view:{market_id}")],
            [InlineKeyboardButton(text="Main Menu", callback_data="action:menu")],
        ])


# ==================== Handlers ====================

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    """Handle /start - show main menu."""
    await state.clear()

    welcome = """**Polymarket Analysis Bot**

I analyze Polymarket prediction markets and generate LLM-ready prompts.

**Features:**
- Parse any Polymarket link
- Generate prompts for GPT, Gemini, or Grok
- Monitor markets for arbitrage opportunities
- Customizable alerts

Send me a Polymarket link or use the menu below."""

    await message.answer(
        welcome,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.main_menu()
    )


@router.message(F.text)
async def handle_text(message: Message, state: FSMContext) -> None:
    """Handle text messages - check for Polymarket URLs."""
    if not message.text:
        return

    # Try to extract a Polymarket URL
    url = PolymarketURLParser.extract_url_from_text(message.text)

    if url:
        await _process_market_url(message, url, state)
    else:
        # Show menu if no URL found
        await message.answer(
            "I didn't find a Polymarket link in your message.\n\n"
            "Send me a Polymarket URL or use the menu:",
            reply_markup=Keyboards.main_menu()
        )


async def _process_market_url(message: Message, url: str, state: FSMContext) -> None:
    """Process a Polymarket URL."""
    # Validate URL
    parsed = PolymarketURLParser.parse(url)
    if not parsed.get("is_valid"):
        await message.answer(
            f"Invalid Polymarket URL: {parsed.get('error', 'Unknown error')}",
            reply_markup=Keyboards.main_menu()
        )
        return

    status_msg = await message.answer("Fetching market data...")

    try:
        client = PolymarketClient()
        market = await client.fetch_market(url)
        await client.close()

        # Cache market
        _market_cache[market.market_id] = market

        # Store in state
        await state.update_data(current_market_id=market.market_id)

        # Build summary
        summary = PromptBuilder.build_market_summary(market)

        # Check if watched
        storage = await get_storage()
        is_watched = False
        if message.from_user:
            watch = await storage.get_watched_market(message.from_user.id, market.market_id)
            is_watched = watch is not None

        await status_msg.edit_text(
            summary,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.market_actions(market.market_id, is_watched)
        )

    except Exception as e:
        logger.error(f"Error fetching market: {e}", exc_info=True)
        await status_msg.edit_text(
            f"Error fetching market: {e}",
            reply_markup=Keyboards.main_menu()
        )


# ==================== Callback Handlers ====================

@router.callback_query(F.data == "action:menu")
async def cb_main_menu(callback: CallbackQuery, state: FSMContext) -> None:
    """Return to main menu."""
    await state.clear()
    await callback.message.edit_text(
        "**Main Menu**\n\nSend me a Polymarket link or choose an option:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.main_menu()
    )
    await callback.answer()


@router.callback_query(F.data == "action:analyze")
async def cb_analyze(callback: CallbackQuery, state: FSMContext) -> None:
    """Start analysis flow."""
    await state.set_state(BotStates.waiting_for_url)
    await callback.message.edit_text(
        "**Analyze Market**\n\nSend me a Polymarket link to analyze.\n\n"
        "Supported formats:\n"
        "- `polymarket.com/event/...`\n"
        "- `polymarket.com/market/...`\n"
        "- Any Polymarket URL with tracking params",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Cancel", callback_data="action:menu")]
        ])
    )
    await callback.answer()


@router.callback_query(F.data == "action:watchlist")
async def cb_watchlist(callback: CallbackQuery) -> None:
    """Show user's watchlist."""
    if not callback.from_user:
        return

    storage = await get_storage()
    watches = await storage.get_watched_markets(callback.from_user.id)

    if not watches:
        await callback.message.edit_text(
            "**Your Watchlist**\n\nNo markets in your watchlist yet.",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.watchlist_empty()
        )
    else:
        lines = ["**Your Watchlist**\n"]
        for watch in watches[:10]:  # Limit to 10
            spread_str = f"{watch.last_spread:.1%}" if watch.last_spread else "N/A"
            title = watch.market_title[:40] + "..." if len(watch.market_title) > 40 else watch.market_title
            lines.append(f"**{title}**")
            lines.append(f"  Last spread: {spread_str}")
            lines.append("")

        # Build keyboard with all items
        buttons = []
        for watch in watches[:10]:
            short_title = watch.market_title[:25] + "..." if len(watch.market_title) > 25 else watch.market_title
            buttons.append([
                InlineKeyboardButton(text=short_title, callback_data=f"market:fetch_url:{watch.market_id}"),
                InlineKeyboardButton(text="X", callback_data=f"watch:remove:{watch.market_id}"),
            ])

        buttons.append([InlineKeyboardButton(text="Back to Menu", callback_data="action:menu")])

        await callback.message.edit_text(
            "\n".join(lines),
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
        )
    await callback.answer()


@router.callback_query(F.data == "action:settings")
async def cb_settings(callback: CallbackQuery) -> None:
    """Show settings menu."""
    if not callback.from_user:
        return

    storage = await get_storage()
    settings = await storage.get_user_settings(callback.from_user.id)

    quiet_str = "Enabled" if settings.quiet_hours_enabled else "Disabled"
    if settings.quiet_hours_enabled and settings.quiet_hours_start is not None:
        quiet_str = f"{settings.quiet_hours_start:02d}:00 - {settings.quiet_hours_end:02d}:00"

    text = f"""**Settings**

**Spread Threshold:** {settings.spread_threshold:.1%}
**Target USD (VWAP):** ${settings.target_usd:.0f}
**Poll Interval:** {settings.poll_interval}s
**Alert Cooldown:** {settings.cooldown_minutes} min
**Quiet Hours:** {quiet_str}

Select a setting to change:"""

    await callback.message.edit_text(
        text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.settings_menu()
    )
    await callback.answer()


@router.callback_query(F.data == "action:help")
async def cb_help(callback: CallbackQuery) -> None:
    """Show help."""
    help_text = """**Help**

**How to use this bot:**

1. **Analyze a market**: Send any Polymarket link
2. **Generate prompts**: Choose GPT, Gemini, or Grok format
3. **Watch for arbitrage**: Add markets to your watchlist
4. **Get alerts**: Configure thresholds in Settings

**Arbitrage Detection:**
The bot monitors order books for "complete set" arbitrage:
- Binary markets: Alert when YES_ask + NO_ask < 1.0 - threshold
- Multi-outcome: Alert when sum of asks < 1.0 - threshold

**Supported URLs:**
- `polymarket.com/event/slug`
- `polymarket.com/event/event-slug/market-slug`
- `polymarket.com/market/slug`

**Prompt Types:**
- **Standard**: Quick analysis prompt
- **Deep Research**: Comprehensive research framework"""

    await callback.message.edit_text(
        help_text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Back to Menu", callback_data="action:menu")]
        ])
    )
    await callback.answer()


# ==================== Market View Callbacks ====================

@router.callback_query(F.data.startswith("market:view:"))
async def cb_market_view(callback: CallbackQuery) -> None:
    """View a cached market."""
    market_id = callback.data.split(":")[2]
    market = _market_cache.get(market_id)

    if not market:
        await callback.answer("Market data expired. Please send the URL again.")
        return

    storage = await get_storage()
    is_watched = False
    if callback.from_user:
        watch = await storage.get_watched_market(callback.from_user.id, market_id)
        is_watched = watch is not None

    summary = PromptBuilder.build_market_summary(market)
    await callback.message.edit_text(
        summary,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.market_actions(market_id, is_watched)
    )
    await callback.answer()


@router.callback_query(F.data.startswith("market:fetch_url:"))
async def cb_market_fetch_url(callback: CallbackQuery, state: FSMContext) -> None:
    """Fetch a market by ID from watchlist."""
    market_id = callback.data.split(":")[2]

    if not callback.from_user:
        return

    storage = await get_storage()
    watch = await storage.get_watched_market(callback.from_user.id, market_id)

    if not watch:
        await callback.answer("Market not found in watchlist")
        return

    await callback.answer("Fetching market...")

    try:
        client = PolymarketClient()
        market = await client.fetch_market(watch.market_url)
        await client.close()

        _market_cache[market.market_id] = market

        summary = PromptBuilder.build_market_summary(market)
        await callback.message.edit_text(
            summary,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.market_actions(market.market_id, is_watched=True)
        )
    except Exception as e:
        await callback.message.edit_text(
            f"Error fetching market: {e}",
            reply_markup=Keyboards.main_menu()
        )


# ==================== Prompt Generation Callbacks ====================

@router.callback_query(F.data.startswith("prompt:"))
async def cb_prompt_select(callback: CallbackQuery) -> None:
    """Select prompt provider."""
    parts = callback.data.split(":")
    provider = parts[1]
    market_id = parts[2]

    market = _market_cache.get(market_id)
    if not market:
        await callback.answer("Market data expired. Please send the URL again.")
        return

    if provider == "all":
        # Generate all prompts
        await callback.answer("Generating all prompts...")
        await _send_all_prompts(callback, market)
    else:
        # Show standard/deep selection
        await callback.message.edit_text(
            f"**Generate {provider.upper()} Prompt**\n\nSelect prompt type:",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=Keyboards.prompt_type_selection(provider, market_id)
        )
        await callback.answer()


@router.callback_query(F.data.startswith("generate:"))
async def cb_generate_prompt(callback: CallbackQuery) -> None:
    """Generate a specific prompt."""
    parts = callback.data.split(":")
    provider_str = parts[1]
    prompt_type = parts[2]
    market_id = parts[3]

    market = _market_cache.get(market_id)
    if not market:
        await callback.answer("Market data expired. Please send the URL again.")
        return

    await callback.answer("Generating prompt...")

    provider = PromptProvider(provider_str)
    prompts = PromptBuilder.build_prompts(market, provider)

    if prompt_type == "standard":
        prompt = prompts.standard_prompt
        label = "Standard Analysis"
    else:
        prompt = prompts.deep_prompt
        label = "Deep Research"

    # Send prompt in parts if needed
    header = f"**{provider_str.upper()} {label} Prompt**\n\n"
    full_text = header + f"```\n{prompt.full_prompt}\n```"

    if len(full_text) > 4000:
        # Split into multiple messages
        await callback.message.answer(header + "_Prompt is long, sending in parts..._", parse_mode=ParseMode.MARKDOWN)

        # Send in chunks
        text = prompt.full_prompt
        chunk_size = 3500
        for i in range(0, len(text), chunk_size):
            chunk = text[i:i + chunk_size]
            await callback.message.answer(f"```\n{chunk}\n```", parse_mode=ParseMode.MARKDOWN)
    else:
        await callback.message.answer(full_text, parse_mode=ParseMode.MARKDOWN)

    await callback.message.edit_text(
        f"Prompt generated for **{market.title}**",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.back_to_market(market_id)
    )


async def _send_all_prompts(callback: CallbackQuery, market: Market) -> None:
    """Send all prompts for all providers."""
    all_prompts = PromptBuilder.build_all_prompts(market)

    await callback.message.edit_text(
        f"Generating prompts for **{market.title}**...",
        parse_mode=ParseMode.MARKDOWN
    )

    for provider, prompts in all_prompts.items():
        # Send standard prompt
        header = f"**{provider.value.upper()} Standard Analysis Prompt**\n\n"
        text = header + f"```\n{prompts.standard_prompt.full_prompt[:3000]}\n```"
        if len(prompts.standard_prompt.full_prompt) > 3000:
            text += "\n_... (truncated - use single prompt button for full text)_"
        await callback.message.answer(_truncate(text), parse_mode=ParseMode.MARKDOWN)

    await callback.message.answer(
        "All prompts generated. Use individual buttons for full deep research prompts.",
        reply_markup=Keyboards.back_to_market(market.market_id)
    )


# ==================== Watchlist Callbacks ====================

@router.callback_query(F.data.startswith("watch:add:"))
async def cb_watch_add(callback: CallbackQuery) -> None:
    """Add market to watchlist."""
    market_id = callback.data.split(":")[2]

    if not callback.from_user:
        return

    market = _market_cache.get(market_id)
    if not market:
        await callback.answer("Market data expired. Please send the URL again.")
        return

    storage = await get_storage()
    settings = await storage.get_user_settings(callback.from_user.id)

    watch = WatchedMarket(
        user_id=callback.from_user.id,
        market_id=market.market_id,
        market_url=market.url or "",
        market_title=market.title,
        poll_interval_seconds=settings.poll_interval,
        spread_threshold=settings.spread_threshold,
        target_usd=settings.target_usd,
    )

    await storage.add_watched_market(watch)
    await callback.answer("Added to watchlist!")

    summary = PromptBuilder.build_market_summary(market)
    await callback.message.edit_text(
        summary + "\n\n_Added to watchlist_",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.market_actions(market_id, is_watched=True)
    )


@router.callback_query(F.data.startswith("watch:remove:"))
async def cb_watch_remove(callback: CallbackQuery) -> None:
    """Confirm removal from watchlist."""
    market_id = callback.data.split(":")[2]

    await callback.message.edit_text(
        f"Remove market `{market_id}` from watchlist?",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.confirm_remove(market_id)
    )
    await callback.answer()


@router.callback_query(F.data.startswith("watch:confirm_remove:"))
async def cb_watch_confirm_remove(callback: CallbackQuery) -> None:
    """Actually remove from watchlist."""
    market_id = callback.data.split(":")[2]

    if not callback.from_user:
        return

    storage = await get_storage()
    await storage.remove_watched_market(callback.from_user.id, market_id)
    await callback.answer("Removed from watchlist")

    # Return to watchlist view
    await cb_watchlist(callback)


# ==================== Settings Callbacks ====================

@router.callback_query(F.data == "settings:threshold")
async def cb_settings_threshold(callback: CallbackQuery) -> None:
    """Show threshold options."""
    await callback.message.edit_text(
        "**Spread Threshold**\n\n"
        "Minimum spread to trigger an alert.\n"
        "Lower = more alerts, higher = larger opportunities only.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.threshold_options()
    )
    await callback.answer()


@router.callback_query(F.data == "settings:target_usd")
async def cb_settings_target_usd(callback: CallbackQuery) -> None:
    """Show target USD options."""
    await callback.message.edit_text(
        "**Target USD**\n\n"
        "Position size for VWAP calculation.\n"
        "Larger sizes may show worse effective prices.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.target_usd_options()
    )
    await callback.answer()


@router.callback_query(F.data == "settings:poll_interval")
async def cb_settings_poll_interval(callback: CallbackQuery) -> None:
    """Show poll interval options."""
    await callback.message.edit_text(
        "**Poll Interval**\n\n"
        "How often to check watched markets.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.poll_interval_options()
    )
    await callback.answer()


@router.callback_query(F.data == "settings:cooldown")
async def cb_settings_cooldown(callback: CallbackQuery) -> None:
    """Show cooldown options."""
    await callback.message.edit_text(
        "**Alert Cooldown**\n\n"
        "Minimum time between alerts for the same market.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.cooldown_options()
    )
    await callback.answer()


@router.callback_query(F.data == "settings:quiet_hours")
async def cb_settings_quiet_hours(callback: CallbackQuery) -> None:
    """Show quiet hours options."""
    await callback.message.edit_text(
        "**Quiet Hours**\n\n"
        "Suppress alerts during specific hours.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=Keyboards.quiet_hours_options()
    )
    await callback.answer()


@router.callback_query(F.data.startswith("set:"))
async def cb_set_setting(callback: CallbackQuery) -> None:
    """Update a setting value."""
    parts = callback.data.split(":")
    setting = parts[1]
    value = parts[2]

    if not callback.from_user:
        return

    storage = await get_storage()
    settings = await storage.get_user_settings(callback.from_user.id)

    if setting == "threshold":
        settings.spread_threshold = float(value)
        msg = f"Spread threshold set to {float(value):.0%}"
    elif setting == "target_usd":
        settings.target_usd = float(value)
        msg = f"Target USD set to ${float(value):.0f}"
    elif setting == "poll_interval":
        settings.poll_interval = int(value)
        msg = f"Poll interval set to {value}s"
    elif setting == "cooldown":
        settings.cooldown_minutes = int(value)
        msg = f"Cooldown set to {value} minutes"
    elif setting == "quiet":
        if value == "enable":
            settings.quiet_hours_enabled = True
            settings.quiet_hours_start = 22
            settings.quiet_hours_end = 8
            msg = "Quiet hours enabled (22:00-08:00)"
        else:
            settings.quiet_hours_enabled = False
            msg = "Quiet hours disabled"
    else:
        await callback.answer("Unknown setting")
        return

    await storage.save_user_settings(settings)
    await callback.answer(msg)

    # Return to settings menu
    await cb_settings(callback)
