"""Arbitrage detection logic for prediction markets."""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from src.polymarket.models import Market, MarketSnapshot

logger = logging.getLogger(__name__)


@dataclass
class OutcomePrice:
    """Price information for a single outcome."""

    outcome_id: str
    outcome_name: str
    best_ask: Optional[float] = None
    best_bid: Optional[float] = None
    vwap_ask: Optional[float] = None
    size_available: Optional[float] = None


@dataclass
class ArbitrageOpportunity:
    """Detected arbitrage opportunity."""

    market_id: str
    market_title: str
    market_url: Optional[str]
    opportunity_type: str  # "binary" or "multi_outcome"
    timestamp: datetime

    # Outcome prices used
    outcome_prices: list[OutcomePrice]

    # Calculated metrics
    total_ask_cost: float  # Sum of best asks
    implied_spread: float  # 1.0 - total_ask_cost (positive = opportunity)
    spread_percentage: float  # As percentage

    # VWAP-based metrics (if available)
    vwap_total_cost: Optional[float] = None
    vwap_spread: Optional[float] = None
    target_size_usd: Optional[float] = None

    # Data quality
    is_top_of_book_only: bool = True
    has_sufficient_liquidity: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def is_actionable(self) -> bool:
        """Check if opportunity appears actionable."""
        return (
            self.implied_spread > 0
            and self.has_sufficient_liquidity
            and all(op.best_ask is not None for op in self.outcome_prices)
        )


class ArbitrageDetector:
    """Detector for complete-set arbitrage opportunities in prediction markets."""

    def __init__(
        self,
        spread_threshold: float = 0.03,
        target_usd: float = 100.0,
        min_liquidity: float = 50.0,
    ):
        """
        Initialize arbitrage detector.

        Args:
            spread_threshold: Minimum spread to consider an opportunity (default 3%)
            target_usd: Target position size for VWAP calculation
            min_liquidity: Minimum liquidity to consider market viable
        """
        self.spread_threshold = spread_threshold
        self.target_usd = target_usd
        self.min_liquidity = min_liquidity

    def detect_opportunity(
        self, market: Market, snapshot: Optional[MarketSnapshot] = None
    ) -> Optional[ArbitrageOpportunity]:
        """
        Detect arbitrage opportunity in a market.

        For binary markets (YES/NO):
        - If YES_ask + NO_ask < 1.0 - threshold, there's an opportunity
        - Buy both outcomes, guaranteed profit when market resolves

        For multi-outcome markets:
        - If sum(outcome_asks) < 1.0 - threshold, there's an opportunity
        - Buy all outcomes for complete set

        Args:
            market: Market data with outcomes
            snapshot: Optional snapshot with order book data

        Returns:
            ArbitrageOpportunity if detected, None otherwise
        """
        if not market.outcomes:
            return None

        # Extract prices from market or snapshot
        outcome_prices = self._extract_outcome_prices(market, snapshot)

        if not outcome_prices:
            return None

        # Calculate total ask cost
        asks = [op.best_ask for op in outcome_prices if op.best_ask is not None]
        if len(asks) != len(outcome_prices):
            # Some outcomes missing ask prices
            return None

        total_ask_cost = sum(asks)
        implied_spread = 1.0 - total_ask_cost
        spread_pct = implied_spread * 100

        # Determine opportunity type
        opportunity_type = "binary" if market.is_binary else "multi_outcome"

        # Calculate VWAP-based spread if available
        vwap_total = None
        vwap_spread = None
        vwap_asks = [op.vwap_ask for op in outcome_prices if op.vwap_ask is not None]
        if len(vwap_asks) == len(outcome_prices):
            vwap_total = sum(vwap_asks)
            vwap_spread = 1.0 - vwap_total

        # Check liquidity
        has_liquidity = True
        if market.liquidity is not None and market.liquidity < self.min_liquidity:
            has_liquidity = False

        # Build notes
        notes = []
        if implied_spread <= 0:
            notes.append("No arbitrage opportunity (spread <= 0)")
        elif implied_spread < self.spread_threshold:
            notes.append(
                f"Spread ({spread_pct:.2f}%) below threshold ({self.spread_threshold * 100:.1f}%)"
            )

        if not has_liquidity:
            notes.append(f"Low liquidity: ${market.liquidity:.0f}")

        is_top_of_book = snapshot is None or not any(
            op.vwap_ask is not None and op.vwap_ask != op.best_ask
            for op in outcome_prices
        )

        if is_top_of_book:
            notes.append("Based on top-of-book prices only")

        opportunity = ArbitrageOpportunity(
            market_id=market.market_id,
            market_title=market.title,
            market_url=market.url,
            opportunity_type=opportunity_type,
            timestamp=datetime.utcnow(),
            outcome_prices=outcome_prices,
            total_ask_cost=total_ask_cost,
            implied_spread=implied_spread,
            spread_percentage=spread_pct,
            vwap_total_cost=vwap_total,
            vwap_spread=vwap_spread,
            target_size_usd=self.target_usd if vwap_total else None,
            is_top_of_book_only=is_top_of_book,
            has_sufficient_liquidity=has_liquidity,
            notes=notes,
        )

        # Only return if above threshold
        if implied_spread >= self.spread_threshold:
            return opportunity

        return None

    def _extract_outcome_prices(
        self, market: Market, snapshot: Optional[MarketSnapshot]
    ) -> list[OutcomePrice]:
        """Extract outcome prices from market data and/or snapshot."""
        outcome_prices = []

        for outcome in market.outcomes:
            op = OutcomePrice(
                outcome_id=outcome.outcome_id,
                outcome_name=outcome.name,
            )

            # Try to get prices from order book first
            if outcome.order_book:
                op.best_ask = outcome.order_book.best_ask
                op.best_bid = outcome.order_book.best_bid
                op.vwap_ask = outcome.order_book.vwap_ask(self.target_usd)

                # Estimate size available at best ask
                if outcome.order_book.asks:
                    top_ask = min(
                        outcome.order_book.asks, key=lambda x: x.price, default=None
                    )
                    if top_ask:
                        op.size_available = top_ask.size

            # Use snapshot data if available
            if snapshot:
                if outcome.outcome_id in snapshot.outcome_best_asks:
                    op.best_ask = snapshot.outcome_best_asks[outcome.outcome_id]
                if outcome.outcome_id in snapshot.outcome_best_bids:
                    op.best_bid = snapshot.outcome_best_bids[outcome.outcome_id]
                if outcome.outcome_id in snapshot.outcome_vwap_asks:
                    op.vwap_ask = snapshot.outcome_vwap_asks[outcome.outcome_id]

            # Fallback to market price as proxy for ask
            if op.best_ask is None and outcome.price is not None:
                op.best_ask = outcome.price
                # Note: using last price as ask proxy is imprecise

            outcome_prices.append(op)

        return outcome_prices

    def check_threshold(
        self, opportunity: ArbitrageOpportunity, threshold: Optional[float] = None
    ) -> bool:
        """
        Check if opportunity meets threshold.

        Args:
            opportunity: Detected opportunity
            threshold: Override threshold (uses default if None)

        Returns:
            True if opportunity exceeds threshold
        """
        thresh = threshold if threshold is not None else self.spread_threshold
        return opportunity.implied_spread >= thresh

    def should_alert(
        self,
        opportunity: ArbitrageOpportunity,
        last_spread: Optional[float],
        delta_improvement: float = 0.005,
    ) -> bool:
        """
        Determine if an alert should be sent.

        Args:
            opportunity: Current opportunity
            last_spread: Last alerted spread
            delta_improvement: Minimum improvement to re-alert

        Returns:
            True if alert should be sent
        """
        if not opportunity.is_actionable:
            return False

        if last_spread is None:
            # First alert for this market
            return True

        # Check if spread improved enough
        improvement = opportunity.implied_spread - last_spread
        return improvement >= delta_improvement

    def format_opportunity(self, opportunity: ArbitrageOpportunity) -> str:
        """
        Format opportunity for display.

        Args:
            opportunity: Detected opportunity

        Returns:
            Formatted string
        """
        lines = [
            f"**Arbitrage Opportunity Detected**",
            "",
            f"**{opportunity.market_title}**",
            f"Type: Complete-set arbitrage ({opportunity.opportunity_type})",
            f"Time: {opportunity.timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')}",
            "",
            "**Prices:**",
        ]

        for op in opportunity.outcome_prices:
            ask_str = f"${op.best_ask:.4f}" if op.best_ask else "N/A"
            lines.append(f"  Buy {op.outcome_name}: {ask_str}")

        lines.extend(
            [
                "",
                f"**Total Cost:** ${opportunity.total_ask_cost:.4f}",
                f"**Implied Spread:** {opportunity.spread_percentage:.2f}%",
            ]
        )

        if opportunity.vwap_spread is not None:
            lines.append(
                f"**VWAP Spread (${opportunity.target_size_usd:.0f}):** "
                f"{opportunity.vwap_spread * 100:.2f}%"
            )

        if opportunity.notes:
            lines.extend(["", "**Notes:**"])
            for note in opportunity.notes:
                lines.append(f"  - {note}")

        lines.extend(
            [
                "",
                "_Execution risk: prices may move; partial fills possible._",
                "_Fees not included in spread calculation._",
            ]
        )

        if opportunity.market_url:
            lines.append(f"\n[View Market]({opportunity.market_url})")

        return "\n".join(lines)
