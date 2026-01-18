"""Tests for arbitrage detection logic."""

import pytest
from datetime import datetime

from src.polymarket.models import Market, MarketOutcome, OrderBook, OrderBookLevel
from src.monitoring.arbitrage import ArbitrageDetector, ArbitrageOpportunity


class TestArbitrageDetector:
    """Tests for arbitrage detection functionality."""

    @pytest.fixture
    def detector(self):
        """Create a detector with default settings."""
        return ArbitrageDetector(
            spread_threshold=0.03,
            target_usd=100.0,
            min_liquidity=50.0,
        )

    @pytest.fixture
    def binary_market_with_opportunity(self):
        """Create a binary market with an arbitrage opportunity."""
        return Market(
            market_id="test-market-1",
            title="Test Binary Market",
            outcomes=[
                MarketOutcome(
                    outcome_id="yes",
                    name="Yes",
                    price=0.45,
                    order_book=OrderBook(
                        outcome_id="yes",
                        outcome_name="Yes",
                        asks=[OrderBookLevel(price=0.45, size=100)],
                        bids=[OrderBookLevel(price=0.44, size=100)],
                    ),
                ),
                MarketOutcome(
                    outcome_id="no",
                    name="No",
                    price=0.45,
                    order_book=OrderBook(
                        outcome_id="no",
                        outcome_name="No",
                        asks=[OrderBookLevel(price=0.45, size=100)],
                        bids=[OrderBookLevel(price=0.44, size=100)],
                    ),
                ),
            ],
            liquidity=1000.0,
        )

    @pytest.fixture
    def binary_market_no_opportunity(self):
        """Create a binary market without an arbitrage opportunity."""
        return Market(
            market_id="test-market-2",
            title="Test Binary Market No Opportunity",
            outcomes=[
                MarketOutcome(
                    outcome_id="yes",
                    name="Yes",
                    price=0.55,
                    order_book=OrderBook(
                        outcome_id="yes",
                        outcome_name="Yes",
                        asks=[OrderBookLevel(price=0.55, size=100)],
                        bids=[OrderBookLevel(price=0.54, size=100)],
                    ),
                ),
                MarketOutcome(
                    outcome_id="no",
                    name="No",
                    price=0.47,
                    order_book=OrderBook(
                        outcome_id="no",
                        outcome_name="No",
                        asks=[OrderBookLevel(price=0.47, size=100)],
                        bids=[OrderBookLevel(price=0.46, size=100)],
                    ),
                ),
            ],
            liquidity=1000.0,
        )

    def test_detect_binary_opportunity(
        self, detector: ArbitrageDetector, binary_market_with_opportunity: Market
    ):
        """Test detection of binary market arbitrage."""
        opportunity = detector.detect_opportunity(binary_market_with_opportunity)

        assert opportunity is not None
        assert opportunity.market_id == "test-market-1"
        assert opportunity.opportunity_type == "binary"
        # Total cost is 0.45 + 0.45 = 0.90, spread = 0.10 (10%)
        assert opportunity.total_ask_cost == pytest.approx(0.90)
        assert opportunity.implied_spread == pytest.approx(0.10)
        assert opportunity.is_actionable

    def test_no_opportunity_detected(
        self, detector: ArbitrageDetector, binary_market_no_opportunity: Market
    ):
        """Test that no opportunity is detected when prices don't support it."""
        opportunity = detector.detect_opportunity(binary_market_no_opportunity)

        # Total cost is 0.55 + 0.47 = 1.02, spread = -0.02 (no opportunity)
        assert opportunity is None

    def test_threshold_check(self, detector: ArbitrageDetector):
        """Test threshold checking."""
        opportunity = ArbitrageOpportunity(
            market_id="test",
            market_title="Test",
            market_url=None,
            opportunity_type="binary",
            timestamp=datetime.utcnow(),
            outcome_prices=[],
            total_ask_cost=0.95,
            implied_spread=0.05,
            spread_percentage=5.0,
        )

        # Default threshold is 0.03, so 0.05 should pass
        assert detector.check_threshold(opportunity)
        # Custom threshold of 0.06 should fail
        assert not detector.check_threshold(opportunity, threshold=0.06)

    def test_should_alert_first_time(self, detector: ArbitrageDetector):
        """Test alert logic for first-time opportunity."""
        opportunity = ArbitrageOpportunity(
            market_id="test",
            market_title="Test",
            market_url=None,
            opportunity_type="binary",
            timestamp=datetime.utcnow(),
            outcome_prices=[],
            total_ask_cost=0.90,
            implied_spread=0.10,
            spread_percentage=10.0,
        )

        # First time (no previous spread) should alert
        assert detector.should_alert(opportunity, last_spread=None)

    def test_should_alert_with_improvement(self, detector: ArbitrageDetector):
        """Test alert logic with spread improvement."""
        opportunity = ArbitrageOpportunity(
            market_id="test",
            market_title="Test",
            market_url=None,
            opportunity_type="binary",
            timestamp=datetime.utcnow(),
            outcome_prices=[],
            total_ask_cost=0.88,
            implied_spread=0.12,
            spread_percentage=12.0,
        )

        # Previous spread was 0.10, new is 0.12, improvement is 0.02
        # Default delta_improvement is 0.005
        assert detector.should_alert(opportunity, last_spread=0.10, delta_improvement=0.005)

    def test_should_not_alert_insufficient_improvement(self, detector: ArbitrageDetector):
        """Test alert suppression when improvement is insufficient."""
        opportunity = ArbitrageOpportunity(
            market_id="test",
            market_title="Test",
            market_url=None,
            opportunity_type="binary",
            timestamp=datetime.utcnow(),
            outcome_prices=[],
            total_ask_cost=0.895,
            implied_spread=0.105,
            spread_percentage=10.5,
        )

        # Previous spread was 0.10, new is 0.105, improvement is 0.005
        # With delta_improvement of 0.01, should not alert
        assert not detector.should_alert(
            opportunity, last_spread=0.10, delta_improvement=0.01
        )

    def test_multi_outcome_market(self, detector: ArbitrageDetector):
        """Test detection with multi-outcome market."""
        market = Market(
            market_id="multi-market",
            title="Multi Outcome Market",
            outcomes=[
                MarketOutcome(outcome_id="a", name="Option A", price=0.25),
                MarketOutcome(outcome_id="b", name="Option B", price=0.25),
                MarketOutcome(outcome_id="c", name="Option C", price=0.25),
                MarketOutcome(outcome_id="d", name="Option D", price=0.15),
            ],
            liquidity=500.0,
        )

        opportunity = detector.detect_opportunity(market)

        # Total = 0.25 + 0.25 + 0.25 + 0.15 = 0.90, spread = 0.10
        assert opportunity is not None
        assert opportunity.opportunity_type == "multi_outcome"
        assert opportunity.implied_spread == pytest.approx(0.10)

    def test_format_opportunity(
        self, detector: ArbitrageDetector, binary_market_with_opportunity: Market
    ):
        """Test opportunity formatting."""
        opportunity = detector.detect_opportunity(binary_market_with_opportunity)

        assert opportunity is not None
        formatted = detector.format_opportunity(opportunity)

        assert "Arbitrage Opportunity" in formatted
        assert "Test Binary Market" in formatted
        assert "10.0%" in formatted or "10%" in formatted
        assert "Buy Yes" in formatted
        assert "Buy No" in formatted
