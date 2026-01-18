"""Inline keyboards for Telegram bot."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


class Keyboards:
    """Factory for inline keyboards."""

    @staticmethod
    def analysis_options(market_id: str) -> InlineKeyboardMarkup:
        """Keyboard for selecting analysis type."""
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Quick Analysis",
                        callback_data=f"analyze:quick:{market_id}",
                    ),
                    InlineKeyboardButton(
                        text="Deep Research",
                        callback_data=f"analyze:deep:{market_id}",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="Get Prompts Only",
                        callback_data=f"prompts:{market_id}",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="Watch for Arbitrage",
                        callback_data=f"watch:{market_id}",
                    ),
                ],
            ]
        )

    @staticmethod
    def watch_options(market_id: str) -> InlineKeyboardMarkup:
        """Keyboard for watch options."""
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Start Watching",
                        callback_data=f"watch:start:{market_id}",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="Custom Settings",
                        callback_data=f"watch:settings:{market_id}",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="Cancel",
                        callback_data="cancel",
                    ),
                ],
            ]
        )

    @staticmethod
    def watchlist_item(market_id: str, market_title: str) -> InlineKeyboardMarkup:
        """Keyboard for watchlist item actions."""
        title_short = market_title[:30] + "..." if len(market_title) > 30 else market_title
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Check Now",
                        callback_data=f"check:{market_id}",
                    ),
                    InlineKeyboardButton(
                        text="Unwatch",
                        callback_data=f"unwatch:{market_id}",
                    ),
                ],
            ]
        )

    @staticmethod
    def confirm_unwatch(market_id: str) -> InlineKeyboardMarkup:
        """Confirmation keyboard for unwatching."""
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Yes, Unwatch",
                        callback_data=f"unwatch:confirm:{market_id}",
                    ),
                    InlineKeyboardButton(
                        text="Cancel",
                        callback_data="cancel",
                    ),
                ],
            ]
        )

    @staticmethod
    def settings_menu() -> InlineKeyboardMarkup:
        """Main settings menu."""
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Spread Threshold",
                        callback_data="settings:threshold",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="Target USD",
                        callback_data="settings:target",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="Cooldown",
                        callback_data="settings:cooldown",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="Quiet Hours",
                        callback_data="settings:quiet",
                    ),
                ],
            ]
        )

    @staticmethod
    def threshold_options() -> InlineKeyboardMarkup:
        """Threshold selection keyboard."""
        return InlineKeyboardMarkup(
            inline_keyboard=[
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
                [
                    InlineKeyboardButton(text="Cancel", callback_data="cancel"),
                ],
            ]
        )

    @staticmethod
    def target_usd_options() -> InlineKeyboardMarkup:
        """Target USD selection keyboard."""
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="$50", callback_data="set:target:50"),
                    InlineKeyboardButton(text="$100", callback_data="set:target:100"),
                    InlineKeyboardButton(text="$250", callback_data="set:target:250"),
                ],
                [
                    InlineKeyboardButton(text="$500", callback_data="set:target:500"),
                    InlineKeyboardButton(text="$1000", callback_data="set:target:1000"),
                    InlineKeyboardButton(text="$5000", callback_data="set:target:5000"),
                ],
                [
                    InlineKeyboardButton(text="Cancel", callback_data="cancel"),
                ],
            ]
        )

    @staticmethod
    def cooldown_options() -> InlineKeyboardMarkup:
        """Cooldown selection keyboard."""
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="15 min", callback_data="set:cooldown:15"),
                    InlineKeyboardButton(text="30 min", callback_data="set:cooldown:30"),
                    InlineKeyboardButton(text="1 hour", callback_data="set:cooldown:60"),
                ],
                [
                    InlineKeyboardButton(text="2 hours", callback_data="set:cooldown:120"),
                    InlineKeyboardButton(text="4 hours", callback_data="set:cooldown:240"),
                    InlineKeyboardButton(text="12 hours", callback_data="set:cooldown:720"),
                ],
                [
                    InlineKeyboardButton(text="Cancel", callback_data="cancel"),
                ],
            ]
        )

    @staticmethod
    def back_to_menu() -> InlineKeyboardMarkup:
        """Simple back button."""
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="Back", callback_data="menu"),
                ],
            ]
        )
