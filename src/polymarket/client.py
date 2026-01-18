"""Polymarket API client for fetching market data."""

import logging
from datetime import datetime
from typing import Any, Optional

import httpx
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from src.config import get_settings
from src.polymarket.models import (
    Market,
    MarketOutcome,
    MarketStatus,
    OrderBook,
    OrderBookLevel,
    MarketSnapshot,
)
from src.polymarket.parser import ParsedURL, PolymarketURLParser, URLType

logger = logging.getLogger(__name__)


class PolymarketAPIError(Exception):
    """Error fetching data from Polymarket API."""

    pass


class PolymarketClient:
    """Client for fetching market data from Polymarket APIs."""

    def __init__(
        self,
        gamma_api_base: Optional[str] = None,
        clob_api_base: Optional[str] = None,
        timeout: float = 30.0,
    ):
        """
        Initialize the Polymarket client.

        Args:
            gamma_api_base: Base URL for Gamma API (market data)
            clob_api_base: Base URL for CLOB API (order book)
            timeout: Request timeout in seconds
        """
        settings = get_settings()
        self.gamma_api_base = (gamma_api_base or settings.polymarket_api_base).rstrip("/")
        self.clob_api_base = (clob_api_base or settings.polymarket_clob_api_base).rstrip("/")
        self.timeout = timeout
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

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.NetworkError)),
    )
    async def _fetch_json(self, url: str) -> dict[str, Any]:
        """Fetch JSON from URL with retry logic."""
        client = await self._get_client()
        logger.debug(f"Fetching: {url}")

        response = await client.get(url)

        if response.status_code == 404:
            raise PolymarketAPIError(f"Resource not found: {url}")
        if response.status_code >= 400:
            raise PolymarketAPIError(
                f"API error {response.status_code}: {response.text[:200]}"
            )

        return response.json()

    async def fetch_market_by_url(self, url: str) -> Market:
        """
        Fetch market data from a Polymarket URL.

        Args:
            url: Polymarket URL (various formats supported)

        Returns:
            Market object with extracted data
        """
        parsed = PolymarketURLParser.parse(url)

        if not parsed.is_valid:
            raise PolymarketAPIError(
                f"Invalid Polymarket URL: {parsed.error_message or 'Unknown error'}"
            )

        return await self.fetch_market_by_parsed_url(parsed)

    async def fetch_market_by_parsed_url(self, parsed: ParsedURL) -> Market:
        """
        Fetch market data from a parsed URL.

        Args:
            parsed: ParsedURL object

        Returns:
            Market object with extracted data
        """
        if parsed.url_type == URLType.EVENT:
            return await self._fetch_event_markets(parsed)

        # For market URLs, try different approaches
        if parsed.slug:
            return await self._fetch_market_by_slug(parsed.slug, parsed)
        if parsed.condition_id:
            return await self._fetch_market_by_condition_id(parsed.condition_id, parsed)
        if parsed.market_id:
            return await self._fetch_market_by_id(parsed.market_id, parsed)

        raise PolymarketAPIError("Could not determine market identifier")

    async def _fetch_event_markets(self, parsed: ParsedURL) -> Market:
        """Fetch market data for an event URL (may contain multiple markets)."""
        if not parsed.event_slug:
            raise PolymarketAPIError("No event slug provided")

        # Try to fetch event data from Gamma API
        url = f"{self.gamma_api_base}/events?slug={parsed.event_slug}"

        try:
            data = await self._fetch_json(url)
        except PolymarketAPIError:
            # Try alternative endpoint
            url = f"{self.gamma_api_base}/events/{parsed.event_slug}"
            data = await self._fetch_json(url)

        # Handle list response
        if isinstance(data, list):
            if not data:
                raise PolymarketAPIError(f"Event not found: {parsed.event_slug}")
            data = data[0]

        return self._parse_event_to_market(data, parsed)

    async def _fetch_market_by_slug(self, slug: str, parsed: ParsedURL) -> Market:
        """Fetch market by slug."""
        # Try markets endpoint first
        url = f"{self.gamma_api_base}/markets?slug={slug}"

        try:
            data = await self._fetch_json(url)
            if isinstance(data, list) and data:
                return self._parse_market_data(data[0], parsed)
        except PolymarketAPIError:
            pass

        # Try direct market endpoint
        url = f"{self.gamma_api_base}/markets/{slug}"
        try:
            data = await self._fetch_json(url)
            return self._parse_market_data(data, parsed)
        except PolymarketAPIError:
            pass

        # If slug might be part of an event, try fetching event
        if parsed.event_slug:
            return await self._fetch_event_markets(parsed)

        raise PolymarketAPIError(f"Market not found: {slug}")

    async def _fetch_market_by_condition_id(
        self, condition_id: str, parsed: ParsedURL
    ) -> Market:
        """Fetch market by condition ID."""
        url = f"{self.gamma_api_base}/markets?condition_id={condition_id}"

        data = await self._fetch_json(url)
        if isinstance(data, list) and data:
            return self._parse_market_data(data[0], parsed)

        raise PolymarketAPIError(f"Market not found for condition: {condition_id}")

    async def _fetch_market_by_id(self, market_id: str, parsed: ParsedURL) -> Market:
        """Fetch market by ID."""
        url = f"{self.gamma_api_base}/markets/{market_id}"

        data = await self._fetch_json(url)
        return self._parse_market_data(data, parsed)

    def _parse_market_data(self, data: dict[str, Any], parsed: ParsedURL) -> Market:
        """Parse raw market data into Market object."""
        missing_fields: list[str] = []

        # Extract basic info
        market_id = data.get("id") or data.get("marketId") or data.get("condition_id", "unknown")
        title = data.get("question") or data.get("title") or "Unknown Market"
        description = data.get("description")
        if not description:
            missing_fields.append("description")

        # Extract rules/resolution
        rules = data.get("resolution_source") or data.get("rules")
        if not rules:
            # Try to find in other fields
            rules = data.get("resolutionSource") or data.get("endDateIso")
            if not rules:
                missing_fields.append("rules")

        # Parse status
        status = self._parse_status(data)

        # Parse outcomes
        outcomes = self._parse_outcomes(data, missing_fields)

        # Parse timestamps
        created_at = self._parse_timestamp(data.get("created_at") or data.get("createdAt"))
        end_date = self._parse_timestamp(data.get("end_date") or data.get("endDate") or data.get("endDateIso"))
        resolved_at = self._parse_timestamp(data.get("resolved_at") or data.get("resolvedAt"))

        if not end_date:
            missing_fields.append("end_date")

        # Parse metrics
        volume = self._parse_float(data.get("volume") or data.get("volumeNum"))
        volume_24h = self._parse_float(data.get("volume24hr"))
        liquidity = self._parse_float(data.get("liquidity") or data.get("liquidityNum"))
        open_interest = self._parse_float(data.get("openInterest"))

        if volume is None:
            missing_fields.append("volume")
        if liquidity is None:
            missing_fields.append("liquidity")

        return Market(
            market_id=str(market_id),
            slug=data.get("slug") or parsed.slug,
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
            open_interest=open_interest,
            url=parsed.original_url,
            event_slug=parsed.event_slug,
            missing_fields=missing_fields,
        )

    def _parse_event_to_market(self, data: dict[str, Any], parsed: ParsedURL) -> Market:
        """Parse event data into a Market object (combines multiple markets)."""
        missing_fields: list[str] = []

        # For events, we combine the markets into outcomes
        event_id = data.get("id") or data.get("slug") or "unknown"
        title = data.get("title") or data.get("question") or "Unknown Event"
        description = data.get("description")

        if not description:
            missing_fields.append("description")

        # Parse markets within the event as outcomes
        markets = data.get("markets", [])
        outcomes: list[MarketOutcome] = []

        for market in markets:
            market_title = market.get("question") or market.get("title") or "Unknown"
            # For events with multiple markets, each market becomes an outcome
            outcome_price = self._parse_float(market.get("outcomePrices"))
            if outcome_price is None:
                # Try to get from tokens
                tokens = market.get("tokens", [])
                if tokens and len(tokens) > 0:
                    outcome_price = self._parse_float(tokens[0].get("price"))

            outcomes.append(
                MarketOutcome(
                    outcome_id=str(market.get("id") or market.get("conditionId", "")),
                    name=market_title,
                    price=outcome_price,
                    token_id=market.get("clobTokenIds", [None])[0] if market.get("clobTokenIds") else None,
                )
            )

        # If no markets found, try to parse as single market with outcomes
        if not outcomes:
            outcomes = self._parse_outcomes(data, missing_fields)

        status = self._parse_status(data)
        end_date = self._parse_timestamp(data.get("endDate") or data.get("end_date"))
        if not end_date:
            missing_fields.append("end_date")

        volume = self._parse_float(data.get("volume") or data.get("volumeNum"))
        liquidity = self._parse_float(data.get("liquidity") or data.get("liquidityNum"))

        if volume is None:
            missing_fields.append("volume")
        if liquidity is None:
            missing_fields.append("liquidity")

        return Market(
            market_id=str(event_id),
            slug=data.get("slug"),
            title=title,
            description=description,
            rules=data.get("resolution_source") or data.get("rules"),
            outcomes=outcomes,
            status=status,
            end_date=end_date,
            retrieved_at=datetime.utcnow(),
            volume=volume,
            liquidity=liquidity,
            url=parsed.original_url,
            event_slug=parsed.event_slug,
            missing_fields=missing_fields,
        )

    def _parse_outcomes(
        self, data: dict[str, Any], missing_fields: list[str]
    ) -> list[MarketOutcome]:
        """Parse outcome data from market response."""
        outcomes: list[MarketOutcome] = []

        # Try different outcome formats
        tokens = data.get("tokens", [])
        if tokens:
            for token in tokens:
                outcome = MarketOutcome(
                    outcome_id=str(token.get("token_id") or token.get("tokenId", "")),
                    name=token.get("outcome") or token.get("name") or "Unknown",
                    price=self._parse_float(token.get("price")),
                    token_id=str(token.get("token_id") or token.get("tokenId", "")),
                )
                outcomes.append(outcome)
            return outcomes

        # Try outcomePrices format (comma-separated)
        outcome_prices_str = data.get("outcomePrices")
        outcomes_list = data.get("outcomes")

        if outcome_prices_str and outcomes_list:
            try:
                # Parse prices (can be JSON string or comma-separated)
                if isinstance(outcome_prices_str, str):
                    if outcome_prices_str.startswith("["):
                        import json
                        prices = json.loads(outcome_prices_str)
                    else:
                        prices = [float(p) for p in outcome_prices_str.split(",")]
                else:
                    prices = outcome_prices_str

                # Parse outcome names
                if isinstance(outcomes_list, str):
                    if outcomes_list.startswith("["):
                        import json
                        outcome_names = json.loads(outcomes_list)
                    else:
                        outcome_names = outcomes_list.split(",")
                else:
                    outcome_names = outcomes_list

                for i, (name, price) in enumerate(zip(outcome_names, prices)):
                    outcomes.append(
                        MarketOutcome(
                            outcome_id=f"outcome_{i}",
                            name=str(name).strip().strip('"'),
                            price=float(price) if price else None,
                        )
                    )
                return outcomes
            except (ValueError, TypeError) as e:
                logger.warning(f"Failed to parse outcomes: {e}")

        # Fallback: binary market assumption
        yes_price = self._parse_float(data.get("bestBid") or data.get("yes_price"))
        no_price = self._parse_float(data.get("bestAsk") or data.get("no_price"))

        if yes_price is not None:
            outcomes.append(
                MarketOutcome(outcome_id="yes", name="Yes", price=yes_price)
            )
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

    def _parse_status(self, data: dict[str, Any]) -> MarketStatus:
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
            if status_lower == "paused":
                return MarketStatus.PAUSED

        # Check if resolved
        if data.get("resolved_at") or data.get("resolvedAt"):
            return MarketStatus.RESOLVED

        # Check if closed
        if data.get("closed"):
            return MarketStatus.CLOSED

        return MarketStatus.UNKNOWN

    def _parse_timestamp(self, value: Any) -> Optional[datetime]:
        """Parse timestamp from various formats."""
        if value is None:
            return None

        if isinstance(value, datetime):
            return value

        if isinstance(value, (int, float)):
            # Unix timestamp
            try:
                if value > 1e12:  # Milliseconds
                    value = value / 1000
                return datetime.utcfromtimestamp(value)
            except (ValueError, OSError):
                return None

        if isinstance(value, str):
            # Try ISO format
            for fmt in [
                "%Y-%m-%dT%H:%M:%S.%fZ",
                "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d",
            ]:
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
                # Handle JSON array format for prices
                if value.startswith("["):
                    import json
                    parsed = json.loads(value)
                    if parsed and len(parsed) > 0:
                        return float(parsed[0])
                return float(value.replace(",", ""))
            except (ValueError, TypeError):
                return None

        return None

    async def fetch_order_book(
        self, token_id: str, outcome_name: str = "Unknown"
    ) -> OrderBook:
        """
        Fetch order book for a specific token.

        Args:
            token_id: CLOB token ID
            outcome_name: Name of the outcome for reference

        Returns:
            OrderBook object
        """
        url = f"{self.clob_api_base}/book"
        params = {"token_id": token_id}

        try:
            client = await self._get_client()
            response = await client.get(url, params=params)

            if response.status_code >= 400:
                logger.warning(f"Order book fetch failed: {response.status_code}")
                return OrderBook(
                    outcome_id=token_id,
                    outcome_name=outcome_name,
                    bids=[],
                    asks=[],
                )

            data = response.json()
            return self._parse_order_book(data, token_id, outcome_name)

        except Exception as e:
            logger.warning(f"Failed to fetch order book: {e}")
            return OrderBook(
                outcome_id=token_id,
                outcome_name=outcome_name,
                bids=[],
                asks=[],
            )

    def _parse_order_book(
        self, data: dict[str, Any], token_id: str, outcome_name: str
    ) -> OrderBook:
        """Parse order book response."""
        bids: list[OrderBookLevel] = []
        asks: list[OrderBookLevel] = []

        for bid in data.get("bids", []):
            try:
                bids.append(
                    OrderBookLevel(
                        price=float(bid.get("price", 0)),
                        size=float(bid.get("size", 0)),
                    )
                )
            except (ValueError, TypeError):
                continue

        for ask in data.get("asks", []):
            try:
                asks.append(
                    OrderBookLevel(
                        price=float(ask.get("price", 0)),
                        size=float(ask.get("size", 0)),
                    )
                )
            except (ValueError, TypeError):
                continue

        return OrderBook(
            outcome_id=token_id,
            outcome_name=outcome_name,
            bids=bids,
            asks=asks,
            timestamp=datetime.utcnow(),
        )

    async def fetch_market_with_order_book(self, url: str) -> Market:
        """
        Fetch market data including order book for all outcomes.

        Args:
            url: Polymarket URL

        Returns:
            Market with order book data populated
        """
        market = await self.fetch_market_by_url(url)

        # Fetch order book for each outcome that has a token_id
        for outcome in market.outcomes:
            if outcome.token_id:
                order_book = await self.fetch_order_book(
                    outcome.token_id, outcome.name
                )
                outcome.order_book = order_book

        return market

    async def create_market_snapshot(
        self, market: Market, target_size_usd: float = 100.0
    ) -> MarketSnapshot:
        """
        Create a point-in-time snapshot for monitoring.

        Args:
            market: Market object (should have order book data)
            target_size_usd: Target size for VWAP calculation

        Returns:
            MarketSnapshot object
        """
        outcome_prices: dict[str, float] = {}
        outcome_best_asks: dict[str, float] = {}
        outcome_best_bids: dict[str, float] = {}
        outcome_vwap_asks: dict[str, Optional[float]] = {}

        for outcome in market.outcomes:
            oid = outcome.outcome_id

            if outcome.price is not None:
                outcome_prices[oid] = outcome.price

            if outcome.order_book:
                if outcome.order_book.best_ask is not None:
                    outcome_best_asks[oid] = outcome.order_book.best_ask
                if outcome.order_book.best_bid is not None:
                    outcome_best_bids[oid] = outcome.order_book.best_bid

                # Calculate VWAP for target size
                vwap = outcome.order_book.vwap_ask(target_size_usd)
                outcome_vwap_asks[oid] = vwap

        return MarketSnapshot(
            market_id=market.market_id,
            timestamp=datetime.utcnow(),
            outcome_prices=outcome_prices,
            outcome_best_asks=outcome_best_asks,
            outcome_best_bids=outcome_best_bids,
            outcome_vwap_asks=outcome_vwap_asks,
            target_size_usd=target_size_usd,
        )

    async def search_markets(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        """
        Search for markets by query.

        Args:
            query: Search query
            limit: Maximum results

        Returns:
            List of market summary dicts
        """
        url = f"{self.gamma_api_base}/markets"
        params = {"_q": query, "_limit": limit, "active": "true"}

        try:
            client = await self._get_client()
            response = await client.get(url, params=params)

            if response.status_code >= 400:
                return []

            data = response.json()
            if isinstance(data, list):
                return data[:limit]
            return []

        except Exception as e:
            logger.warning(f"Market search failed: {e}")
            return []
