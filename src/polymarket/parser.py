"""Polymarket URL parsing and normalization."""

import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional
from urllib.parse import parse_qs, urlparse


class URLType(str, Enum):
    """Type of Polymarket URL."""

    EVENT = "event"  # /event/{slug}
    MARKET = "market"  # /market/{slug} or direct market
    UNKNOWN = "unknown"


@dataclass
class ParsedURL:
    """Parsed Polymarket URL information."""

    url_type: URLType
    slug: Optional[str] = None
    event_slug: Optional[str] = None
    market_id: Optional[str] = None
    condition_id: Optional[str] = None
    original_url: str = ""
    is_valid: bool = False
    error_message: Optional[str] = None

    @property
    def canonical_identifier(self) -> Optional[str]:
        """Get the canonical identifier for API lookups."""
        return self.slug or self.market_id or self.condition_id


class PolymarketURLParser:
    """Parser for Polymarket URLs supporting various formats."""

    # Valid Polymarket domains
    VALID_DOMAINS = {
        "polymarket.com",
        "www.polymarket.com",
        "app.polymarket.com",
        "gamma-api.polymarket.com",
    }

    # URL patterns
    PATTERNS = {
        # /event/{event-slug}
        "event": re.compile(r"/event/([a-zA-Z0-9_-]+)/?"),
        # /event/{event-slug}/{market-slug}
        "event_market": re.compile(r"/event/([a-zA-Z0-9_-]+)/([a-zA-Z0-9_-]+)/?"),
        # /market/{market-slug}
        "market": re.compile(r"/market/([a-zA-Z0-9_-]+)/?"),
        # Direct condition ID in path
        "condition_id": re.compile(r"/([0-9a-fA-F]{64})/?"),
        # Gamma API market endpoint
        "gamma_market": re.compile(r"/markets/([a-zA-Z0-9_-]+)/?"),
        # Gamma API event endpoint
        "gamma_event": re.compile(r"/events/([a-zA-Z0-9_-]+)/?"),
    }

    @classmethod
    def parse(cls, url: str) -> ParsedURL:
        """
        Parse a Polymarket URL and extract market/event identifiers.

        Supports:
        - https://polymarket.com/event/{event-slug}
        - https://polymarket.com/event/{event-slug}/{market-slug}
        - https://polymarket.com/market/{market-slug}
        - https://polymarket.com/{condition-id}
        - URLs with query parameters (tracking, etc.)
        - Various subdomain variations

        Args:
            url: The URL to parse

        Returns:
            ParsedURL with extracted information
        """
        url = url.strip()

        # Add protocol if missing
        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        try:
            parsed = urlparse(url)
        except Exception as e:
            return ParsedURL(
                url_type=URLType.UNKNOWN,
                original_url=url,
                is_valid=False,
                error_message=f"Invalid URL format: {e}",
            )

        # Validate domain
        domain = parsed.netloc.lower()
        if not any(domain == d or domain.endswith("." + d) for d in cls.VALID_DOMAINS):
            return ParsedURL(
                url_type=URLType.UNKNOWN,
                original_url=url,
                is_valid=False,
                error_message=f"Not a Polymarket domain: {domain}",
            )

        path = parsed.path

        # Try event with market pattern first (more specific)
        match = cls.PATTERNS["event_market"].match(path)
        if match:
            event_slug, market_slug = match.groups()
            return ParsedURL(
                url_type=URLType.MARKET,
                slug=market_slug,
                event_slug=event_slug,
                original_url=url,
                is_valid=True,
            )

        # Try event pattern
        match = cls.PATTERNS["event"].match(path)
        if match:
            event_slug = match.group(1)
            return ParsedURL(
                url_type=URLType.EVENT,
                event_slug=event_slug,
                original_url=url,
                is_valid=True,
            )

        # Try market pattern
        match = cls.PATTERNS["market"].match(path)
        if match:
            market_slug = match.group(1)
            return ParsedURL(
                url_type=URLType.MARKET,
                slug=market_slug,
                original_url=url,
                is_valid=True,
            )

        # Try Gamma API patterns
        match = cls.PATTERNS["gamma_market"].match(path)
        if match:
            market_slug = match.group(1)
            return ParsedURL(
                url_type=URLType.MARKET,
                slug=market_slug,
                original_url=url,
                is_valid=True,
            )

        match = cls.PATTERNS["gamma_event"].match(path)
        if match:
            event_slug = match.group(1)
            return ParsedURL(
                url_type=URLType.EVENT,
                event_slug=event_slug,
                original_url=url,
                is_valid=True,
            )

        # Try condition ID pattern (64 hex chars)
        match = cls.PATTERNS["condition_id"].match(path)
        if match:
            condition_id = match.group(1)
            return ParsedURL(
                url_type=URLType.MARKET,
                condition_id=condition_id,
                original_url=url,
                is_valid=True,
            )

        # Check query parameters for market/event IDs
        query_params = parse_qs(parsed.query)

        if "market" in query_params:
            market_id = query_params["market"][0]
            return ParsedURL(
                url_type=URLType.MARKET,
                market_id=market_id,
                original_url=url,
                is_valid=True,
            )

        if "event" in query_params:
            event_id = query_params["event"][0]
            return ParsedURL(
                url_type=URLType.EVENT,
                event_slug=event_id,
                original_url=url,
                is_valid=True,
            )

        # Could not parse
        return ParsedURL(
            url_type=URLType.UNKNOWN,
            original_url=url,
            is_valid=False,
            error_message="Could not extract market or event identifier from URL",
        )

    @classmethod
    def is_valid_polymarket_url(cls, url: str) -> bool:
        """Quick check if URL is a valid Polymarket URL."""
        result = cls.parse(url)
        return result.is_valid

    @classmethod
    def extract_all_urls(cls, text: str) -> list[ParsedURL]:
        """
        Extract all Polymarket URLs from a text string.

        Args:
            text: Text potentially containing Polymarket URLs

        Returns:
            List of ParsedURL objects for found URLs
        """
        # Simple URL extraction pattern
        url_pattern = re.compile(
            r"https?://(?:www\.|app\.)?polymarket\.com[^\s<>\"']*",
            re.IGNORECASE,
        )

        urls = url_pattern.findall(text)
        return [cls.parse(url) for url in urls]

    @classmethod
    def normalize_url(cls, url: str) -> Optional[str]:
        """
        Normalize a Polymarket URL to canonical form.

        Args:
            url: Original URL

        Returns:
            Normalized URL or None if invalid
        """
        parsed = cls.parse(url)
        if not parsed.is_valid:
            return None

        base = "https://polymarket.com"

        if parsed.url_type == URLType.EVENT:
            if parsed.event_slug:
                return f"{base}/event/{parsed.event_slug}"

        if parsed.url_type == URLType.MARKET:
            if parsed.slug:
                if parsed.event_slug:
                    return f"{base}/event/{parsed.event_slug}/{parsed.slug}"
                return f"{base}/market/{parsed.slug}"
            if parsed.condition_id:
                return f"{base}/{parsed.condition_id}"

        return parsed.original_url
