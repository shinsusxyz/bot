"""Tests for Polymarket URL parser."""

import pytest
from src.polymarket.parser import PolymarketURLParser, URLType


class TestPolymarketURLParser:
    """Tests for URL parsing functionality."""

    def test_parse_event_url(self):
        """Test parsing event URLs."""
        url = "https://polymarket.com/event/presidential-election-2024"
        result = PolymarketURLParser.parse(url)

        assert result.is_valid
        assert result.url_type == URLType.EVENT
        assert result.event_slug == "presidential-election-2024"

    def test_parse_event_market_url(self):
        """Test parsing event/market combination URLs."""
        url = "https://polymarket.com/event/presidential-election-2024/will-trump-win"
        result = PolymarketURLParser.parse(url)

        assert result.is_valid
        assert result.url_type == URLType.MARKET
        assert result.event_slug == "presidential-election-2024"
        assert result.slug == "will-trump-win"

    def test_parse_market_url(self):
        """Test parsing direct market URLs."""
        url = "https://polymarket.com/market/some-market-slug"
        result = PolymarketURLParser.parse(url)

        assert result.is_valid
        assert result.url_type == URLType.MARKET
        assert result.slug == "some-market-slug"

    def test_parse_url_with_www(self):
        """Test parsing URLs with www subdomain."""
        url = "https://www.polymarket.com/event/test-event"
        result = PolymarketURLParser.parse(url)

        assert result.is_valid
        assert result.event_slug == "test-event"

    def test_parse_url_with_tracking_params(self):
        """Test parsing URLs with tracking parameters."""
        url = "https://polymarket.com/event/test-event?ref=twitter&utm_source=social"
        result = PolymarketURLParser.parse(url)

        assert result.is_valid
        assert result.event_slug == "test-event"

    def test_parse_url_without_protocol(self):
        """Test parsing URLs without protocol."""
        url = "polymarket.com/event/test-event"
        result = PolymarketURLParser.parse(url)

        assert result.is_valid
        assert result.event_slug == "test-event"

    def test_parse_invalid_domain(self):
        """Test rejection of non-Polymarket domains."""
        url = "https://notpolymarket.com/event/test"
        result = PolymarketURLParser.parse(url)

        assert not result.is_valid
        assert "Not a Polymarket domain" in (result.error_message or "")

    def test_parse_invalid_path(self):
        """Test handling of unrecognized paths."""
        url = "https://polymarket.com/unknown/path/here"
        result = PolymarketURLParser.parse(url)

        assert not result.is_valid

    def test_parse_condition_id(self):
        """Test parsing URLs with condition IDs."""
        condition_id = "a" * 64  # 64 hex characters
        url = f"https://polymarket.com/{condition_id}"
        result = PolymarketURLParser.parse(url)

        assert result.is_valid
        assert result.url_type == URLType.MARKET
        assert result.condition_id == condition_id

    def test_is_valid_polymarket_url(self):
        """Test the convenience validity checker."""
        assert PolymarketURLParser.is_valid_polymarket_url(
            "https://polymarket.com/event/test"
        )
        assert not PolymarketURLParser.is_valid_polymarket_url("https://google.com")

    def test_extract_all_urls(self):
        """Test extracting multiple URLs from text."""
        text = """
        Check out these markets:
        https://polymarket.com/event/market-1
        and also https://polymarket.com/event/market-2
        """
        urls = PolymarketURLParser.extract_all_urls(text)

        assert len(urls) == 2
        assert all(u.is_valid for u in urls)

    def test_normalize_url(self):
        """Test URL normalization."""
        url = "www.polymarket.com/event/test-event?tracking=true"
        normalized = PolymarketURLParser.normalize_url(url)

        assert normalized == "https://polymarket.com/event/test-event"

    def test_normalize_invalid_url(self):
        """Test normalization of invalid URLs."""
        url = "https://invalid.com/test"
        normalized = PolymarketURLParser.normalize_url(url)

        assert normalized is None
