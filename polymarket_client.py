"""Polymarket API client for fetching and parsing market data."""

import re
import json
import logging
from datetime import datetime
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

import httpx

from config import get_config

logger = logging.getLogger(__name__)


class MarketStatus(str, Enum):
    """Market status enumeration."""
    ACTIVE = "active"
    RESOLVED = "resolved"
    CLOSED = "closed"
    UNKNOWN = "unknown"


@dataclass
class OrderBookLevel:
    """Single level in an order book."""
    price: float
    size: float


@dataclass
class OrderBook:
    """Order book for a single outcome."""
    outcome_id: str
    outcome_name: str
    bids: list[OrderBookLevel] = field(default_factory=list)
    asks: list[OrderBookLevel] = field(default_factory=list)
    timestamp: datetime = field(default_factory=datetime.utcnow)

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


@dataclass
class MarketOutcome:
    """Individual outcome in a market."""
    outcome_id: str
    name: str
    price: Optional[float] = None
    token_id: Optional[str] = None
    order_book: Optional[OrderBook] = None

    @property
    def probability_pct(self) -> Optional[float]:
        """Get probability as percentage."""
        if self.price is None:
            return None
        return self.price * 100


@dataclass
class Market:
    """Complete market data structure."""
    market_id: str
    slug: Optional[str] = None
    condition_id: Optional[str] = None
    title: str = "Unknown Market"
    description: Optional[str] = None
    rules: Optional[str] = None
    outcomes: list[MarketOutcome] = field(default_factory=list)
    status: MarketStatus = MarketStatus.UNKNOWN
    created_at: Optional[datetime] = None
    end_date: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    retrieved_at: datetime = field(default_factory=datetime.utcnow)
    volume: Optional[float] = None
    volume_24h: Optional[float] = None
    liquidity: Optional[float] = None
    url: Optional[str] = None
    event_slug: Optional[str] = None
    missing_fields: list[str] = field(default_factory=list)

    @property
    def is_binary(self) -> bool:
        """Check if this is a binary (Yes/No) market."""
        if len(self.outcomes) != 2:
            return False
        names = {o.name.lower() for o in self.outcomes}
        return names == {"yes", "no"}

    def get_outcome_by_name(self, name: str) -> Optional[MarketOutcome]:
        """Get outcome by name (case-insensitive)."""
        name_lower = name.lower()
        for outcome in self.outcomes:
            if outcome.name.lower() == name_lower:
                return outcome
        return None


class PolymarketURLParser:
    """Parser for Polymarket URLs supporting various formats."""

    VALID_DOMAINS = {"polymarket.com", "www.polymarket.com", "app.polymarket.com"}

    PATTERNS = {
        "event_market": re.compile(r"/event/([a-zA-Z0-9_-]+)/([a-zA-Z0-9_-]+)/?"),
        "event": re.compile(r"/event/([a-zA-Z0-9_-]+)/?"),
        "market": re.compile(r"/market/([a-zA-Z0-9_-]+)/?"),
        "condition_id": re.compile(r"/([0-9a-fA-F]{64})/?"),
    }

    @classmethod
    def parse(cls, url: str) -> dict[str, Any]:
        """
        Parse a Polymarket URL and extract identifiers.

        Returns dict with: is_valid, url_type, slug, event_slug, condition_id, error
        """
        url = url.strip()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        try:
            parsed = urlparse(url)
        except Exception as e:
            return {"is_valid": False, "error": f"Invalid URL format: {e}"}

        domain = parsed.netloc.lower()
        if not any(domain == d or domain.endswith("." + d) for d in cls.VALID_DOMAINS):
            return {"is_valid": False, "error": f"Not a Polymarket domain: {domain}"}

        path = parsed.path

        # Try event/market pattern first
        match = cls.PATTERNS["event_market"].match(path)
        if match:
            return {
                "is_valid": True,
                "url_type": "market",
                "event_slug": match.group(1),
                "slug": match.group(2),
                "original_url": url,
            }

        # Try event pattern
        match = cls.PATTERNS["event"].match(path)
        if match:
            return {
                "is_valid": True,
                "url_type": "event",
                "event_slug": match.group(1),
                "original_url": url,
            }

        # Try market pattern
        match = cls.PATTERNS["market"].match(path)
        if match:
            return {
                "is_valid": True,
                "url_type": "market",
                "slug": match.group(1),
                "original_url": url,
            }

        # Try condition ID
        match = cls.PATTERNS["condition_id"].match(path)
        if match:
            return {
                "is_valid": True,
                "url_type": "market",
                "condition_id": match.group(1),
                "original_url": url,
            }

        # Check query params
        query_params = parse_qs(parsed.query)
        if "market" in query_params:
            return {
                "is_valid": True,
                "url_type": "market",
                "market_id": query_params["market"][0],
                "original_url": url,
            }

        return {"is_valid": False, "error": "Could not extract market identifier from URL"}

    @classmethod
    def extract_url_from_text(cls, text: str) -> Optional[str]:
        """Extract first Polymarket URL from text."""
        pattern = re.compile(
            r"https?://(?:www\.|app\.)?polymarket\.com[^\s<>\"']*",
            re.IGNORECASE,
        )
        match = pattern.search(text)
        return match.group(0) if match else None


class PolymarketClient:
    """Client for fetching market data from Polymarket APIs."""

    def __init__(self):
        config = get_config()
        self.gamma_api_base = config.polymarket_api_base.rstrip("/")
        self.clob_api_base = config.polymarket_clob_api_base.rstrip("/")
        self.timeout = 30.0
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create the HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout),
                headers={
                    "User-Agent": "PolymarketTelegramBot/1.0",
                    "Accept": "application/json",
                },
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def _fetch_json(self, url: str) -> dict[str, Any]:
        """Fetch JSON from URL."""
        client = await self._get_client()
        logger.debug(f"Fetching: {url}")

        response = await client.get(url)

        if response.status_code == 404:
            raise ValueError(f"Resource not found: {url}")
        if response.status_code >= 400:
            raise ValueError(f"API error {response.status_code}: {response.text[:200]}")

        return response.json()

    async def fetch_market(self, url: str) -> Market:
        """Fetch market data from a Polymarket URL."""
        parsed = PolymarketURLParser.parse(url)

        if not parsed.get("is_valid"):
            raise ValueError(parsed.get("error", "Invalid URL"))

        if parsed.get("url_type") == "event":
            return await self._fetch_event(parsed)
        else:
            return await self._fetch_market(parsed)

    async def _fetch_event(self, parsed: dict) -> Market:
        """Fetch event data."""
        event_slug = parsed.get("event_slug")
        url = f"{self.gamma_api_base}/events?slug={event_slug}"

        try:
            data = await self._fetch_json(url)
        except ValueError:
            url = f"{self.gamma_api_base}/events/{event_slug}"
            data = await self._fetch_json(url)

        if isinstance(data, list):
            if not data:
                raise ValueError(f"Event not found: {event_slug}")
            data = data[0]

        return self._parse_event_data(data, parsed)

    async def _fetch_market(self, parsed: dict) -> Market:
        """Fetch market data."""
        slug = parsed.get("slug")
        condition_id = parsed.get("condition_id")
        market_id = parsed.get("market_id")

        if slug:
            url = f"{self.gamma_api_base}/markets?slug={slug}"
            try:
                data = await self._fetch_json(url)
                if isinstance(data, list) and data:
                    return self._parse_market_data(data[0], parsed)
            except ValueError:
                pass

            url = f"{self.gamma_api_base}/markets/{slug}"
            data = await self._fetch_json(url)
            return self._parse_market_data(data, parsed)

        if condition_id:
            url = f"{self.gamma_api_base}/markets?condition_id={condition_id}"
            data = await self._fetch_json(url)
            if isinstance(data, list) and data:
                return self._parse_market_data(data[0], parsed)

        if market_id:
            url = f"{self.gamma_api_base}/markets/{market_id}"
            data = await self._fetch_json(url)
            return self._parse_market_data(data, parsed)

        raise ValueError("Could not determine market identifier")

    def _parse_market_data(self, data: dict, parsed: dict) -> Market:
        """Parse raw market data into Market object."""
        missing_fields = []

        market_id = str(data.get("id") or data.get("marketId") or data.get("condition_id", "unknown"))
        title = data.get("question") or data.get("title") or "Unknown Market"
        description = data.get("description")
        if not description:
            missing_fields.append("description")

        rules = data.get("resolution_source") or data.get("rules") or data.get("resolutionSource")
        if not rules:
            missing_fields.append("rules")

        status = self._parse_status(data)
        outcomes = self._parse_outcomes(data, missing_fields)

        created_at = self._parse_timestamp(data.get("created_at") or data.get("createdAt"))
        end_date = self._parse_timestamp(data.get("end_date") or data.get("endDate") or data.get("endDateIso"))
        resolved_at = self._parse_timestamp(data.get("resolved_at") or data.get("resolvedAt"))

        if not end_date:
            missing_fields.append("end_date")

        volume = self._parse_float(data.get("volume") or data.get("volumeNum"))
        volume_24h = self._parse_float(data.get("volume24hr"))
        liquidity = self._parse_float(data.get("liquidity") or data.get("liquidityNum"))

        return Market(
            market_id=market_id,
            slug=data.get("slug") or parsed.get("slug"),
            condition_id=data.get("condition_id") or data.get("conditionId"),
            title=title,
            description=description,
            rules=rules,
            outcomes=outcomes,
            status=status,
            created_at=created_at,
            end_date=end_date,
            resolved_at=resolved_at,
            retrieved_at=datetime.utcnow(),
            volume=volume,
            volume_24h=volume_24h,
            liquidity=liquidity,
            url=parsed.get("original_url"),
            event_slug=parsed.get("event_slug"),
            missing_fields=missing_fields,
        )

    def _parse_event_data(self, data: dict, parsed: dict) -> Market:
        """Parse event data into Market object."""
        missing_fields = []

        event_id = str(data.get("id") or data.get("slug") or "unknown")
        title = data.get("title") or data.get("question") or "Unknown Event"
        description = data.get("description")
        if not description:
            missing_fields.append("description")

        markets = data.get("markets", [])
        outcomes = []

        for market in markets:
            market_title = market.get("question") or market.get("title") or "Unknown"
            outcome_price = self._parse_float(market.get("outcomePrices"))
            if outcome_price is None:
                tokens = market.get("tokens", [])
                if tokens:
                    outcome_price = self._parse_float(tokens[0].get("price"))

            token_ids = market.get("clobTokenIds", [])
            outcomes.append(
                MarketOutcome(
                    outcome_id=str(market.get("id") or market.get("conditionId", "")),
                    name=market_title,
                    price=outcome_price,
                    token_id=token_ids[0] if token_ids else None,
                )
            )

        if not outcomes:
            outcomes = self._parse_outcomes(data, missing_fields)

        status = self._parse_status(data)
        end_date = self._parse_timestamp(data.get("endDate") or data.get("end_date"))
        if not end_date:
            missing_fields.append("end_date")

        return Market(
            market_id=event_id,
            slug=data.get("slug"),
            title=title,
            description=description,
            rules=data.get("resolution_source") or data.get("rules"),
            outcomes=outcomes,
            status=status,
            end_date=end_date,
            retrieved_at=datetime.utcnow(),
            volume=self._parse_float(data.get("volume")),
            liquidity=self._parse_float(data.get("liquidity")),
            url=parsed.get("original_url"),
            event_slug=parsed.get("event_slug"),
            missing_fields=missing_fields,
        )

    def _parse_outcomes(self, data: dict, missing_fields: list) -> list[MarketOutcome]:
        """Parse outcome data from market response."""
        outcomes = []

        tokens = data.get("tokens", [])
        if tokens:
            for token in tokens:
                outcomes.append(
                    MarketOutcome(
                        outcome_id=str(token.get("token_id") or token.get("tokenId", "")),
                        name=token.get("outcome") or token.get("name") or "Unknown",
                        price=self._parse_float(token.get("price")),
                        token_id=str(token.get("token_id") or token.get("tokenId", "")),
                    )
                )
            return outcomes

        outcome_prices_str = data.get("outcomePrices")
        outcomes_list = data.get("outcomes")

        if outcome_prices_str and outcomes_list:
            try:
                if isinstance(outcome_prices_str, str):
                    if outcome_prices_str.startswith("["):
                        prices = json.loads(outcome_prices_str)
                    else:
                        prices = [float(p) for p in outcome_prices_str.split(",")]
                else:
                    prices = outcome_prices_str

                if isinstance(outcomes_list, str):
                    if outcomes_list.startswith("["):
                        outcome_names = json.loads(outcomes_list)
                    else:
                        outcome_names = outcomes_list.split(",")
                else:
                    outcome_names = outcomes_list

                clob_token_ids = data.get("clobTokenIds", [])
                if isinstance(clob_token_ids, str):
                    clob_token_ids = json.loads(clob_token_ids) if clob_token_ids.startswith("[") else []

                for i, (name, price) in enumerate(zip(outcome_names, prices)):
                    token_id = clob_token_ids[i] if i < len(clob_token_ids) else None
                    outcomes.append(
                        MarketOutcome(
                            outcome_id=f"outcome_{i}",
                            name=str(name).strip().strip('"'),
                            price=float(price) if price else None,
                            token_id=str(token_id) if token_id else None,
                        )
                    )
                return outcomes
            except (ValueError, TypeError) as e:
                logger.warning(f"Failed to parse outcomes: {e}")

        yes_price = self._parse_float(data.get("bestBid") or data.get("yes_price"))
        if yes_price is not None:
            no_price = self._parse_float(data.get("bestAsk") or data.get("no_price"))
            outcomes.append(MarketOutcome(outcome_id="yes", name="Yes", price=yes_price))
            outcomes.append(
                MarketOutcome(
                    outcome_id="no",
                    name="No",
                    price=no_price if no_price is not None else (1.0 - yes_price),
                )
            )
        elif not outcomes:
            missing_fields.append("outcomes")

        return outcomes

    def _parse_status(self, data: dict) -> MarketStatus:
        """Parse market status from data."""
        status_str = data.get("active") or data.get("status") or data.get("closed")

        if isinstance(status_str, bool):
            return MarketStatus.ACTIVE if status_str else MarketStatus.CLOSED

        if isinstance(status_str, str):
            status_lower = status_str.lower()
            if status_lower in ("active", "open", "true"):
                return MarketStatus.ACTIVE
            if status_lower in ("resolved", "settled"):
                return MarketStatus.RESOLVED
            if status_lower in ("closed", "false"):
                return MarketStatus.CLOSED

        if data.get("resolved_at") or data.get("resolvedAt"):
            return MarketStatus.RESOLVED

        return MarketStatus.UNKNOWN

    def _parse_timestamp(self, value: Any) -> Optional[datetime]:
        """Parse timestamp from various formats."""
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        if isinstance(value, (int, float)):
            try:
                if value > 1e12:
                    value = value / 1000
                return datetime.utcfromtimestamp(value)
            except (ValueError, OSError):
                return None
        if isinstance(value, str):
            for fmt in ["%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"]:
                try:
                    return datetime.strptime(value, fmt)
                except ValueError:
                    continue
        return None

    def _parse_float(self, value: Any) -> Optional[float]:
        """Parse float from various formats."""
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                if value.startswith("["):
                    parsed = json.loads(value)
                    if parsed and len(parsed) > 0:
                        return float(parsed[0])
                return float(value.replace(",", ""))
            except (ValueError, TypeError):
                return None
        return None

    async def fetch_order_book(self, token_id: str, outcome_name: str = "Unknown") -> OrderBook:
        """Fetch order book for a specific token."""
        url = f"{self.clob_api_base}/book"
        params = {"token_id": token_id}

        try:
            client = await self._get_client()
            response = await client.get(url, params=params)

            if response.status_code >= 400:
                logger.warning(f"Order book fetch failed: {response.status_code}")
                return OrderBook(outcome_id=token_id, outcome_name=outcome_name)

            data = response.json()
            return self._parse_order_book(data, token_id, outcome_name)

        except Exception as e:
            logger.warning(f"Failed to fetch order book: {e}")
            return OrderBook(outcome_id=token_id, outcome_name=outcome_name)

    def _parse_order_book(self, data: dict, token_id: str, outcome_name: str) -> OrderBook:
        """Parse order book response."""
        bids = []
        asks = []

        for bid in data.get("bids", []):
            try:
                bids.append(OrderBookLevel(price=float(bid["price"]), size=float(bid["size"])))
            except (ValueError, TypeError, KeyError):
                continue

        for ask in data.get("asks", []):
            try:
                asks.append(OrderBookLevel(price=float(ask["price"]), size=float(ask["size"])))
            except (ValueError, TypeError, KeyError):
                continue

        return OrderBook(
            outcome_id=token_id,
            outcome_name=outcome_name,
            bids=bids,
            asks=asks,
            timestamp=datetime.utcnow(),
        )

    async def fetch_market_with_order_book(self, url: str) -> Market:
        """Fetch market data including order book for all outcomes."""
        market = await self.fetch_market(url)

        for outcome in market.outcomes:
            if outcome.token_id:
                outcome.order_book = await self.fetch_order_book(outcome.token_id, outcome.name)

        return market
