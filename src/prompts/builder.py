"""Prompt builder for generating LLM analysis prompts."""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from src.polymarket.models import Market, MarketStatus


@dataclass
class GeneratedPrompts:
    """Container for generated prompts."""

    standard_prompt: str
    deep_research_prompt: str
    market_summary: str


class PromptBuilder:
    """Builder for creating LLM prompts from market data."""

    @classmethod
    def build_prompts(cls, market: Market) -> GeneratedPrompts:
        """
        Generate standard and deep research prompts from market data.

        Args:
            market: Market object with extracted data

        Returns:
            GeneratedPrompts containing both prompts and market summary
        """
        market_summary = cls._build_market_summary(market)
        standard_prompt = cls._build_standard_prompt(market)
        deep_research_prompt = cls._build_deep_research_prompt(market)

        return GeneratedPrompts(
            standard_prompt=standard_prompt,
            deep_research_prompt=deep_research_prompt,
            market_summary=market_summary,
        )

    @classmethod
    def _build_market_summary(cls, market: Market) -> str:
        """Build a concise market summary for display."""
        lines = [
            f"**{market.title}**",
            "",
            f"Market ID: `{market.market_id}`",
            f"Status: {market.status.value.title()}",
            f"Retrieved: {market.retrieved_at.strftime('%Y-%m-%d %H:%M:%S UTC')}",
        ]

        if market.url:
            lines.append(f"Link: {market.url}")

        lines.append("")
        lines.append("**Outcomes & Probabilities:**")
        lines.append("```")

        # Format outcomes as a table
        max_name_len = max(len(o.name) for o in market.outcomes) if market.outcomes else 10
        for outcome in market.outcomes:
            price_str = f"{outcome.price:.1%}" if outcome.price is not None else "N/A"
            lines.append(f"{outcome.name:<{max_name_len}}  {price_str:>8}")

        lines.append("```")

        # Add metrics if available
        metrics = []
        if market.volume is not None:
            metrics.append(f"Volume: ${market.volume:,.0f}")
        if market.liquidity is not None:
            metrics.append(f"Liquidity: ${market.liquidity:,.0f}")
        if market.volume_24h is not None:
            metrics.append(f"24h Volume: ${market.volume_24h:,.0f}")

        if metrics:
            lines.append("")
            lines.append(" | ".join(metrics))

        # Add timestamps
        if market.end_date:
            lines.append(f"End Date: {market.end_date.strftime('%Y-%m-%d')}")

        # Note missing fields
        if market.missing_fields:
            lines.append("")
            lines.append(f"_Missing data: {', '.join(market.missing_fields)}_")

        return "\n".join(lines)

    @classmethod
    def _build_outcomes_table(cls, market: Market) -> str:
        """Build formatted outcomes table."""
        if not market.outcomes:
            return "No outcomes available"

        lines = ["| Outcome | Price | Implied Probability |", "|---------|-------|---------------------|"]

        for outcome in market.outcomes:
            if outcome.price is not None:
                price_str = f"${outcome.price:.4f}"
                prob_str = f"{outcome.price:.1%}"
            else:
                price_str = "N/A"
                prob_str = "N/A"

            lines.append(f"| {outcome.name} | {price_str} | {prob_str} |")

        return "\n".join(lines)

    @classmethod
    def _build_standard_prompt(cls, market: Market) -> str:
        """Build the standard LLM analysis prompt."""
        outcomes_table = cls._build_outcomes_table(market)

        prompt = f"""# Polymarket Analysis Request

## Market Information
- **Title**: {market.title}
- **Market ID**: {market.market_id}
- **URL**: {market.url or 'Not available'}
- **Status**: {market.status.value.title()}
- **Data Retrieved**: {market.retrieved_at.strftime('%Y-%m-%d %H:%M:%S UTC')}

## Market Description
{market.description or '_Description not available_'}

## Resolution Rules
{market.rules or '_Resolution rules not available_'}

## Current Outcomes & Prices
{outcomes_table}

## Market Metrics
- **Total Volume**: {f'${market.volume:,.0f}' if market.volume else 'Not available'}
- **Liquidity**: {f'${market.liquidity:,.0f}' if market.liquidity else 'Not available'}
- **24h Volume**: {f'${market.volume_24h:,.0f}' if market.volume_24h else 'Not available'}
- **End Date**: {market.end_date.strftime('%Y-%m-%d') if market.end_date else 'Not available'}

## Data Quality Notes
{cls._build_data_quality_notes(market)}

---

## Analysis Instructions

Please analyze this prediction market and provide:

1. **Market Overview**: What is this market about and how will it resolve? Summarize the resolution criteria.

2. **Current Pricing Interpretation**: What do the current odds/prices imply? What scenarios are being "priced in" by the market?

3. **Key Drivers**: What factors or events would most likely cause significant price movements?

4. **Scenario Analysis**:
   - **Base Case**: Most likely outcome path based on current information
   - **Bull Case**: What would need to happen for the leading outcome's probability to increase significantly
   - **Bear Case**: What would need to happen for the leading outcome's probability to decrease significantly

5. **Catalysts & Timeline**: What upcoming events, dates, or announcements could materially affect this market?

6. **Uncertainty & Risks**: What information is unknown or uncertain? What could invalidate the current pricing?

## Output Requirements
- Base all analysis on the provided data and publicly available information
- Clearly distinguish between facts (from the data) and interpretations/assumptions
- Do not fabricate or hallucinate information not present in the market data
- Acknowledge uncertainty where appropriate
- If resolution rules are missing, note that interpretation may be uncertain

Please provide both:
1. **FULL ANALYSIS**: Comprehensive analysis covering all sections above
2. **TL;DR**: 5-8 bullet points summarizing the key insights, current odds interpretation, and main factors to watch"""

        return prompt

    @classmethod
    def _build_deep_research_prompt(cls, market: Market) -> str:
        """Build the deep research prompt for extended reasoning."""
        outcomes_table = cls._build_outcomes_table(market)

        prompt = f"""# Deep Research Analysis: Polymarket Prediction Market

## Overview & Context

You are conducting an in-depth research analysis of a prediction market. This analysis should be thorough, considering multiple angles, historical parallels, and nuanced factors that may not be immediately obvious.

## Market Data

### Basic Information
- **Title**: {market.title}
- **Market ID**: {market.market_id}
- **URL**: {market.url or 'Not available'}
- **Status**: {market.status.value.title()}
- **Data Retrieved**: {market.retrieved_at.strftime('%Y-%m-%d %H:%M:%S UTC')}

### Description
{market.description or '_Description not available_'}

### Resolution Criteria
{market.rules or '_Resolution rules not available - interpretation may be uncertain_'}

### Current Market State
{outcomes_table}

### Market Metrics
- Volume: {f'${market.volume:,.0f}' if market.volume else 'N/A'}
- Liquidity: {f'${market.liquidity:,.0f}' if market.liquidity else 'N/A'}
- 24h Volume: {f'${market.volume_24h:,.0f}' if market.volume_24h else 'N/A'}
- End Date: {market.end_date.strftime('%Y-%m-%d') if market.end_date else 'N/A'}

### Data Completeness
{cls._build_data_quality_notes(market)}

---

## Deep Research Framework

Please conduct a comprehensive analysis following this framework:

### 1. Resolution Mechanics Deep Dive
- How exactly will this market resolve? What is the resolution source?
- Are there any ambiguities or edge cases in the resolution criteria?
- What is the timeline for resolution?
- Could there be disputes about the resolution outcome?

### 2. Historical Context & Base Rates
- What similar situations or markets have existed in the past?
- What were the outcomes of comparable events?
- What base rates should we consider when assessing probabilities?
- How have prediction markets historically performed on similar questions?

### 3. Stakeholder Analysis
- Who are the key actors that can influence this outcome?
- What are their incentives and likely behaviors?
- Are there any coordination or game-theoretic considerations?

### 4. Information Asymmetry Assessment
- What do market participants likely know that isn't public?
- What information advantages might insiders have?
- Are there signs of informed trading (unusual volume, price movements)?

### 5. Multi-Factor Probability Model
For each major outcome, consider:
- Independent factors that support this outcome
- Independent factors that oppose this outcome
- Conditional dependencies between factors
- Tail risk scenarios

### 6. Contrarian Analysis
- Why might the market be wrong?
- What assumptions are baked into current prices that could be incorrect?
- What scenarios would surprise the market?

### 7. Information Sources & Update Triggers
- What data sources should be monitored?
- What events would constitute significant updates to the probability estimate?
- What leading indicators might provide early signals?

### 8. Market Microstructure
- Is liquidity sufficient for the market to be informationally efficient?
- Are there any technical factors affecting prices (e.g., arbitrage constraints)?
- How might market structure affect price discovery?

---

## Output Format

Please structure your deep research as follows:

### Executive Summary (2-3 paragraphs)
High-level synthesis of your findings and key conclusions.

### Detailed Analysis
Cover each framework section with thorough analysis.

### Probability Assessment
- Your probability estimates vs. market prices
- Confidence level in your estimates
- Key uncertainties that could change your assessment

### Watch List
- 5-10 specific things to monitor that would update the analysis
- Potential catalysts with estimated timing

### TL;DR
5-8 bullet points with:
- Current market probability and what it implies
- Your assessment of whether the market is fairly priced
- Top 3 factors that could move the market
- Key dates or events to watch

### Disclaimers
Note any limitations in your analysis, data gaps, and areas of uncertainty."""

        return prompt

    @classmethod
    def _build_data_quality_notes(cls, market: Market) -> str:
        """Build notes about data quality and missing fields."""
        notes = []

        if market.missing_fields:
            notes.append(f"- Missing fields: {', '.join(market.missing_fields)}")

        if not market.description:
            notes.append("- No market description available - context may be limited")

        if not market.rules:
            notes.append("- Resolution rules not available - interpretation uncertain")

        if market.status == MarketStatus.UNKNOWN:
            notes.append("- Market status could not be determined")

        if not any(o.price is not None for o in market.outcomes):
            notes.append("- No price data available for outcomes")

        if not notes:
            notes.append("- All key fields successfully retrieved")

        return "\n".join(notes)

    @classmethod
    def build_analysis_request(
        cls,
        market: Market,
        mode: str = "standard",
        custom_instructions: Optional[str] = None,
    ) -> str:
        """
        Build the actual prompt to send to the LLM.

        Args:
            market: Market data
            mode: 'standard' or 'deep'
            custom_instructions: Optional additional instructions

        Returns:
            Complete prompt for LLM
        """
        prompts = cls.build_prompts(market)

        base_prompt = (
            prompts.standard_prompt if mode == "standard" else prompts.deep_research_prompt
        )

        if custom_instructions:
            base_prompt += f"\n\n## Additional Instructions\n{custom_instructions}"

        return base_prompt

    @classmethod
    def build_tldr_extraction_prompt(cls, full_analysis: str, market: Market) -> str:
        """
        Build a prompt to extract TL;DR from full analysis.

        Args:
            full_analysis: The full analysis text
            market: Original market data

        Returns:
            Prompt to extract TL;DR
        """
        return f"""Based on the following analysis of the prediction market "{market.title}",
extract and format a concise TL;DR summary.

## Full Analysis
{full_analysis}

## Current Odds
{cls._build_outcomes_table(market)}

---

## Instructions

Create a TL;DR with exactly 5-8 bullet points covering:
1. What the market is about (1 bullet)
2. Current leading outcome and its probability (1 bullet)
3. Why the market is priced this way - what's being priced in (1-2 bullets)
4. Top factors that could change the outcome (2-3 bullets)
5. Key dates or events to watch (1 bullet)

Format each bullet point concisely (max 2 sentences each).
Start with a one-line summary of the market."""
