"""Data models for Polymarket market data."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class MarketStatus(str, Enum):
    """Market status enumeration."""

    ACTIVE = "active"
    RESOLVED = "resolved"
    CLOSED = "closed"
    PAUSED = "paused"
    UNKNOWN = "unknown"


class OrderBookLevel(BaseModel):
    """Single level in an order book."""

    price: float = Field(..., ge=0, le=1, description="Price level (0-1)")
    size: float = Field(..., ge=0, description="Size available at this price")


class OrderBook(BaseModel):
    """Order book for a single outcome."""

    outcome_id: str = Field(..., description="Outcome/token ID")
    outcome_name: str = Field(..., description="Outcome name (e.g., 'Yes', 'No')")
    bids: list[OrderBookLevel] = Field(default_factory=list, description="Bid levels (buy orders)")
    asks: list[OrderBookLevel] = Field(default_factory=list, description="Ask levels (sell orders)")
    timestamp: datetime = Field(default_factory=datetime.utcnow, description="Snapshot timestamp")

    @property
    def best_bid(self) -> Optional[float]:
        """Get best bid price (highest buy order)."""
        if not self.bids:
            return None
        return max(level.price for level in self.bids)

    @property
    def best_ask(self) -> Optional[float]:
        """Get best ask price (lowest sell order)."""
        if not self.asks:
            return None
        return min(level.price for level in self.asks)

    @property
    def spread(self) -> Optional[float]:
        """Get bid-ask spread."""
        if self.best_bid is None or self.best_ask is None:
            return None
        return self.best_ask - self.best_bid

    def vwap_ask(self, target_size: float) -> Optional[float]:
        """Calculate volume-weighted average price to buy target_size."""
        if not self.asks:
            return None

        sorted_asks = sorted(self.asks, key=lambda x: x.price)
        total_cost = 0.0
        total_size = 0.0

        for level in sorted_asks:
            remaining = target_size - total_size
            if remaining <= 0:
                break
            fill_size = min(level.size, remaining)
            total_cost += fill_size * level.price
            total_size += fill_size

        if total_size == 0:
            return None

        return total_cost / total_size

    def vwap_bid(self, target_size: float) -> Optional[float]:
        """Calculate volume-weighted average price to sell target_size."""
        if not self.bids:
            return None

        sorted_bids = sorted(self.bids, key=lambda x: x.price, reverse=True)
        total_proceeds = 0.0
        total_size = 0.0

        for level in sorted_bids:
            remaining = target_size - total_size
            if remaining <= 0:
                break
            fill_size = min(level.size, remaining)
            total_proceeds += fill_size * level.price
            total_size += fill_size

        if total_size == 0:
            return None

        return total_proceeds / total_size


class MarketOutcome(BaseModel):
    """Individual outcome in a market."""

    outcome_id: str = Field(..., description="Unique outcome/token ID")
    name: str = Field(..., description="Outcome name (e.g., 'Yes', 'Donald Trump')")
    price: Optional[float] = Field(
        default=None, ge=0, le=1, description="Current price (implied probability)"
    )
    token_id: Optional[str] = Field(default=None, description="CLOB token ID for trading")
    order_book: Optional[OrderBook] = Field(default=None, description="Order book snapshot")

    @property
    def probability_pct(self) -> Optional[float]:
        """Get probability as percentage."""
        if self.price is None:
            return None
        return self.price * 100


class Market(BaseModel):
    """Complete market data structure."""

    market_id: str = Field(..., description="Unique market identifier")
    slug: Optional[str] = Field(default=None, description="URL slug for the market")
    condition_id: Optional[str] = Field(default=None, description="Condition ID for resolution")

    title: str = Field(..., description="Market title/question")
    description: Optional[str] = Field(default=None, description="Market description")
    rules: Optional[str] = Field(default=None, description="Resolution rules/criteria")

    outcomes: list[MarketOutcome] = Field(default_factory=list, description="Market outcomes")
    status: MarketStatus = Field(default=MarketStatus.UNKNOWN, description="Market status")

    # Timestamps
    created_at: Optional[datetime] = Field(default=None, description="Market creation time")
    end_date: Optional[datetime] = Field(default=None, description="Market end date")
    resolved_at: Optional[datetime] = Field(default=None, description="Resolution timestamp")
    retrieved_at: datetime = Field(
        default_factory=datetime.utcnow, description="Data retrieval timestamp"
    )

    # Optional metrics
    volume: Optional[float] = Field(default=None, ge=0, description="Total trading volume (USD)")
    volume_24h: Optional[float] = Field(default=None, ge=0, description="24h trading volume (USD)")
    liquidity: Optional[float] = Field(default=None, ge=0, description="Current liquidity (USD)")
    open_interest: Optional[float] = Field(default=None, ge=0, description="Open interest")

    # Source info
    url: Optional[str] = Field(default=None, description="Original market URL")
    event_slug: Optional[str] = Field(default=None, description="Parent event slug if applicable")

    # Extraction metadata
    missing_fields: list[str] = Field(
        default_factory=list, description="Fields that could not be retrieved"
    )

    @property
    def is_binary(self) -> bool:
        """Check if this is a binary (Yes/No) market."""
        if len(self.outcomes) != 2:
            return False
        names = {o.name.lower() for o in self.outcomes}
        return names == {"yes", "no"}

    @property
    def outcome_prices_sum(self) -> float:
        """Sum of all outcome prices (should be ~1.0 for well-formed markets)."""
        return sum(o.price for o in self.outcomes if o.price is not None)

    def get_outcome_by_name(self, name: str) -> Optional[MarketOutcome]:
        """Get outcome by name (case-insensitive)."""
        name_lower = name.lower()
        for outcome in self.outcomes:
            if outcome.name.lower() == name_lower:
                return outcome
        return None

    def to_summary_dict(self) -> dict:
        """Convert to a summary dictionary for display."""
        return {
            "title": self.title,
            "market_id": self.market_id,
            "status": self.status.value,
            "retrieved_at": self.retrieved_at.isoformat(),
            "outcomes": [
                {"name": o.name, "price": o.price, "probability_pct": o.probability_pct}
                for o in self.outcomes
            ],
            "volume": self.volume,
            "liquidity": self.liquidity,
            "missing_fields": self.missing_fields,
        }


class MarketSnapshot(BaseModel):
    """Point-in-time snapshot of market state for monitoring."""

    market_id: str = Field(..., description="Market identifier")
    timestamp: datetime = Field(default_factory=datetime.utcnow, description="Snapshot timestamp")

    # Outcome prices at snapshot time
    outcome_prices: dict[str, float] = Field(
        default_factory=dict, description="Outcome ID -> price mapping"
    )

    # Best asks for arbitrage calculation
    outcome_best_asks: dict[str, float] = Field(
        default_factory=dict, description="Outcome ID -> best ask price mapping"
    )

    # Best bids for reference
    outcome_best_bids: dict[str, float] = Field(
        default_factory=dict, description="Outcome ID -> best bid price mapping"
    )

    # VWAP prices for target size
    outcome_vwap_asks: dict[str, Optional[float]] = Field(
        default_factory=dict, description="Outcome ID -> VWAP ask for target size"
    )
    target_size_usd: Optional[float] = Field(
        default=None, description="Target size used for VWAP calculation"
    )

    @property
    def total_ask_price(self) -> float:
        """Sum of best ask prices across all outcomes."""
        return sum(self.outcome_best_asks.values())

    @property
    def implied_spread(self) -> float:
        """Calculate implied spread: 1.0 - sum(best_asks)."""
        return 1.0 - self.total_ask_price

    def vwap_spread(self) -> Optional[float]:
        """Calculate spread using VWAP prices."""
        vwap_sum = sum(v for v in self.outcome_vwap_asks.values() if v is not None)
        if vwap_sum == 0:
            return None
        return 1.0 - vwap_sum
