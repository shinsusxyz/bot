"""
Prompt builder for generating LLM-ready prompts for different providers.

Generates prompts tailored to:
- GPT (OpenAI) - system/user message structure
- Gemini (Google) - instruction-based structure
- Grok (xAI) - conversational with reasoning emphasis

Each provider gets both Standard and Deep Research prompts.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from polymarket_client import Market, MarketStatus


class PromptProvider(str, Enum):
    """Supported LLM providers for prompt generation."""
    GPT = "gpt"
    GEMINI = "gemini"
    GROK = "grok"


@dataclass
class GeneratedPrompt:
    """Container for a generated prompt."""
    provider: PromptProvider
    prompt_type: str  # "standard" or "deep"
    system_message: Optional[str]  # For GPT-style
    user_message: str
    full_prompt: str  # Combined for display


@dataclass
class MarketPrompts:
    """All prompts for a market."""
    market_summary: str
    standard_prompt: GeneratedPrompt
    deep_prompt: GeneratedPrompt


class PromptBuilder:
    """Builder for generating provider-specific LLM prompts."""

    # Output format requirements (shared across all providers)
    OUTPUT_FORMAT = """
## Required Output Format

### TL;DR (5-8 bullet points)
- Concise summary of the market and current odds
- Key factors driving the prices
- Main risks or uncertainties
- What could change the odds significantly

### Full Analysis

1. **Market & Resolution Summary**
   - What the market is about
   - How and when it will resolve
   - Resolution source/criteria

2. **Current Odds & Implications**
   - What the current prices imply
   - What scenarios are being "priced in"
   - Any notable price movements or trends

3. **Key Drivers & Catalysts**
   - Factors that could move prices up
   - Factors that could move prices down
   - Upcoming events that matter

4. **Scenario Analysis**
   - Base case (most likely)
   - Bull case (probability increases)
   - Bear case (probability decreases)

5. **What to Watch**
   - Key indicators to monitor
   - Information sources to check
   - Timeline of important dates

6. **Missing Data & Disclaimers**
   - What information is unavailable
   - Key uncertainties
   - Limitations of the analysis
"""

    @classmethod
    def build_market_summary(cls, market: Market) -> str:
        """Build a clean market summary for display."""
        lines = [
            f"**{market.title}**",
            "",
            f"Retrieved: {market.retrieved_at.strftime('%Y-%m-%d %H:%M:%S UTC')}",
            f"Status: {market.status.value.title()}",
        ]

        if market.url:
            lines.append(f"Link: {market.url}")

        lines.extend(["", "**Outcomes & Probabilities:**", "```"])

        max_name_len = max((len(o.name) for o in market.outcomes), default=10)
        for outcome in market.outcomes:
            price_str = f"{outcome.price:.1%}" if outcome.price is not None else "N/A"
            lines.append(f"{outcome.name:<{max_name_len}}  {price_str:>8}")

        lines.append("```")

        metrics = []
        if market.volume is not None:
            metrics.append(f"Volume: ${market.volume:,.0f}")
        if market.liquidity is not None:
            metrics.append(f"Liquidity: ${market.liquidity:,.0f}")

        if metrics:
            lines.extend(["", " | ".join(metrics)])

        if market.end_date:
            lines.append(f"End Date: {market.end_date.strftime('%Y-%m-%d')}")

        if market.rules:
            rules_preview = market.rules[:200] + "..." if len(market.rules) > 200 else market.rules
            lines.extend(["", "**Resolution Rules:**", f"_{rules_preview}_"])

        if market.missing_fields:
            lines.extend(["", f"_Missing data: {', '.join(market.missing_fields)}_"])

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
    def _build_market_data_section(cls, market: Market) -> str:
        """Build the market data section (shared across providers)."""
        outcomes_table = cls._build_outcomes_table(market)

        return f"""## Market Data (Retrieved: {market.retrieved_at.strftime('%Y-%m-%d %H:%M:%S UTC')})

**Title:** {market.title}
**Market ID:** {market.market_id}
**URL:** {market.url or 'Not available'}
**Status:** {market.status.value.title()}

### Description
{market.description or '_Description not available_'}

### Resolution Rules
{market.rules or '_Resolution rules not available - interpret with caution_'}

### Current Outcomes & Prices
{outcomes_table}

### Market Metrics
- **Total Volume:** {f'${market.volume:,.0f}' if market.volume else 'N/A'}
- **Liquidity:** {f'${market.liquidity:,.0f}' if market.liquidity else 'N/A'}
- **24h Volume:** {f'${market.volume_24h:,.0f}' if market.volume_24h else 'N/A'}
- **End Date:** {market.end_date.strftime('%Y-%m-%d') if market.end_date else 'N/A'}

### Data Quality Notes
{cls._build_data_notes(market)}
"""

    @classmethod
    def _build_data_notes(cls, market: Market) -> str:
        """Build notes about data quality."""
        notes = []
        if market.missing_fields:
            notes.append(f"- Missing fields: {', '.join(market.missing_fields)}")
        if not market.rules:
            notes.append("- Resolution rules unavailable - interpretation may be uncertain")
        if market.status == MarketStatus.UNKNOWN:
            notes.append("- Market status could not be determined")
        if not notes:
            notes.append("- All key fields successfully retrieved")
        return "\n".join(notes)

    @classmethod
    def _build_constraints(cls) -> str:
        """Build the anti-hallucination constraints section."""
        return """## Critical Constraints

1. **Do NOT invent or hallucinate facts** - Only use information provided in the market data above
2. **Clearly separate**:
   - KNOWN DATA: Information from the market data section
   - ASSUMPTIONS: Logical inferences you're making
   - TO VERIFY: External information that would help but isn't provided
3. **Provide uncertainty ranges** - Don't give false precision; use ranges when uncertain
4. **Scenario-based reasoning** - Consider multiple possibilities, not just the most likely
5. **If external information is needed**, explicitly list:
   - What information would help
   - Why it's relevant
   - Where it might be found
"""

    # ==================== GPT Prompts ====================

    @classmethod
    def build_gpt_standard(cls, market: Market) -> GeneratedPrompt:
        """Build standard GPT prompt with system/user structure."""
        system_message = """You are an expert prediction market analyst. Your task is to analyze market data and provide balanced, evidence-based analysis.

Key principles:
- Base analysis ONLY on provided data
- Distinguish facts from interpretations
- Never fabricate information
- Acknowledge uncertainty explicitly
- Use scenario-based reasoning"""

        market_data = cls._build_market_data_section(market)

        user_message = f"""{market_data}

{cls._build_constraints()}

{cls.OUTPUT_FORMAT}

Please analyze this prediction market and provide your analysis following the required output format above."""

        full_prompt = f"""=== GPT STANDARD ANALYSIS PROMPT ===

[SYSTEM MESSAGE]
{system_message}

[USER MESSAGE]
{user_message}
"""

        return GeneratedPrompt(
            provider=PromptProvider.GPT,
            prompt_type="standard",
            system_message=system_message,
            user_message=user_message,
            full_prompt=full_prompt,
        )

    @classmethod
    def build_gpt_deep(cls, market: Market) -> GeneratedPrompt:
        """Build deep research GPT prompt."""
        system_message = """You are a senior prediction market researcher conducting deep analysis. Your task is to provide comprehensive, multi-faceted analysis considering historical context, stakeholder incentives, information asymmetries, and edge cases.

Key principles:
- Thorough, systematic analysis
- Consider contrarian viewpoints
- Identify what the market might be missing
- Historical parallels and base rates
- Game-theoretic considerations"""

        market_data = cls._build_market_data_section(market)

        user_message = f"""{market_data}

{cls._build_constraints()}

## Deep Research Framework

Please conduct comprehensive analysis covering:

### 1. Resolution Mechanics
- Exact resolution criteria and potential ambiguities
- Resolution timeline and sources
- Edge cases that could affect resolution

### 2. Historical Context
- Similar past markets or events
- Historical base rates
- How prediction markets performed on similar questions

### 3. Stakeholder Analysis
- Key actors who influence the outcome
- Their incentives and likely behaviors
- Coordination dynamics

### 4. Information Asymmetry
- What might informed participants know?
- Signs of informed trading (unusual volume, price movements)
- What public information is being incorporated vs ignored?

### 5. Contrarian Analysis
- Why might the market be wrong?
- What assumptions are baked into current prices?
- What scenarios would surprise the market?

### 6. Multi-Factor Model
For each major outcome:
- Supporting factors
- Opposing factors
- Dependencies between factors
- Tail risks

{cls.OUTPUT_FORMAT}

Provide thorough analysis following all sections above, then the required output format."""

        full_prompt = f"""=== GPT DEEP RESEARCH PROMPT ===

[SYSTEM MESSAGE]
{system_message}

[USER MESSAGE]
{user_message}
"""

        return GeneratedPrompt(
            provider=PromptProvider.GPT,
            prompt_type="deep",
            system_message=system_message,
            user_message=user_message,
            full_prompt=full_prompt,
        )

    # ==================== Gemini Prompts ====================

    @classmethod
    def build_gemini_standard(cls, market: Market) -> GeneratedPrompt:
        """Build standard Gemini prompt with instruction structure."""
        market_data = cls._build_market_data_section(market)

        prompt = f"""<instruction>
You are analyzing a prediction market. Provide balanced, evidence-based analysis using ONLY the data provided below. Do not invent facts or make claims without evidence.
</instruction>

<context>
{market_data}
</context>

<constraints>
{cls._build_constraints()}
</constraints>

<output_requirements>
{cls.OUTPUT_FORMAT}
</output_requirements>

<task>
Analyze the prediction market data above. Follow all constraints carefully. Structure your response according to the output requirements.

Begin your analysis:
</task>"""

        return GeneratedPrompt(
            provider=PromptProvider.GEMINI,
            prompt_type="standard",
            system_message=None,
            user_message=prompt,
            full_prompt=f"=== GEMINI STANDARD ANALYSIS PROMPT ===\n\n{prompt}",
        )

    @classmethod
    def build_gemini_deep(cls, market: Market) -> GeneratedPrompt:
        """Build deep research Gemini prompt."""
        market_data = cls._build_market_data_section(market)

        prompt = f"""<instruction>
You are a senior prediction market researcher. Conduct comprehensive deep analysis considering historical context, stakeholder dynamics, information asymmetries, and potential market inefficiencies. Be thorough and systematic.
</instruction>

<context>
{market_data}
</context>

<constraints>
{cls._build_constraints()}
</constraints>

<research_framework>
Analyze the following dimensions:

1. RESOLUTION MECHANICS
   - Exact criteria and ambiguities
   - Timeline and sources
   - Edge cases

2. HISTORICAL CONTEXT
   - Similar past events
   - Base rates
   - Prediction market track record on similar questions

3. STAKEHOLDER ANALYSIS
   - Key actors and their incentives
   - Game-theoretic considerations
   - Coordination dynamics

4. INFORMATION ANALYSIS
   - Potential informed trading signals
   - Public information incorporation
   - Information gaps

5. CONTRARIAN PERSPECTIVE
   - Why the market might be wrong
   - Embedded assumptions in prices
   - Surprise scenarios

6. PROBABILITY MODEL
   - Supporting factors per outcome
   - Opposing factors per outcome
   - Factor dependencies
   - Tail risks
</research_framework>

<output_requirements>
{cls.OUTPUT_FORMAT}
</output_requirements>

<task>
Conduct deep research analysis covering all framework dimensions, then provide output in the required format.

Begin your analysis:
</task>"""

        return GeneratedPrompt(
            provider=PromptProvider.GEMINI,
            prompt_type="deep",
            system_message=None,
            user_message=prompt,
            full_prompt=f"=== GEMINI DEEP RESEARCH PROMPT ===\n\n{prompt}",
        )

    # ==================== Grok Prompts ====================

    @classmethod
    def build_grok_standard(cls, market: Market) -> GeneratedPrompt:
        """Build standard Grok prompt with reasoning emphasis."""
        market_data = cls._build_market_data_section(market)

        prompt = f"""I need you to analyze a prediction market. Think through this step-by-step with clear reasoning.

MARKET DATA:
{market_data}

IMPORTANT RULES:
{cls._build_constraints()}

YOUR TASK:
1. First, understand what this market is asking and how it resolves
2. Look at the current odds and think about what they imply
3. Consider what factors could move the odds in either direction
4. Think about scenarios - what's the base case? What could go wrong? What could go better than expected?
5. Be honest about what you don't know

{cls.OUTPUT_FORMAT}

Think through this carefully and provide your analysis. Show your reasoning as you go."""

        return GeneratedPrompt(
            provider=PromptProvider.GROK,
            prompt_type="standard",
            system_message=None,
            user_message=prompt,
            full_prompt=f"=== GROK STANDARD ANALYSIS PROMPT ===\n\n{prompt}",
        )

    @classmethod
    def build_grok_deep(cls, market: Market) -> GeneratedPrompt:
        """Build deep research Grok prompt."""
        market_data = cls._build_market_data_section(market)

        prompt = f"""I need a thorough, deep-dive analysis of a prediction market. This should be comprehensive - think like a professional researcher who's betting real money.

MARKET DATA:
{market_data}

CRITICAL RULES:
{cls._build_constraints()}

DEEP RESEARCH APPROACH:
Let's think through this systematically:

STEP 1 - UNDERSTAND THE MECHANICS
- How exactly does this market resolve?
- Are there any tricky edge cases or ambiguities?
- What's the timeline?

STEP 2 - HISTORICAL THINKING
- Have we seen similar situations before?
- What happened in those cases?
- What base rates should we consider?

STEP 3 - WHO ARE THE PLAYERS?
- Who has influence over the outcome?
- What are their incentives?
- Are there coordination dynamics at play?

STEP 4 - INFORMATION EDGE
- What might insiders know that we don't?
- Is there unusual trading activity?
- What information is the market pricing in vs ignoring?

STEP 5 - STEELMAN THE CONTRARIAN VIEW
- Why might the market be wrong?
- What's baked into current prices that might be incorrect?
- What would surprise everyone?

STEP 6 - BUILD A MENTAL MODEL
- For each outcome: what are the supporting factors? opposing factors?
- How do factors depend on each other?
- What are the tail risks?

{cls.OUTPUT_FORMAT}

Now, work through each step with careful reasoning. Don't skip steps. Show your thinking, then provide the structured output."""

        return GeneratedPrompt(
            provider=PromptProvider.GROK,
            prompt_type="deep",
            system_message=None,
            user_message=prompt,
            full_prompt=f"=== GROK DEEP RESEARCH PROMPT ===\n\n{prompt}",
        )

    # ==================== Main Builder Methods ====================

    @classmethod
    def build_prompts(cls, market: Market, provider: PromptProvider) -> MarketPrompts:
        """
        Build both standard and deep prompts for a specific provider.

        Args:
            market: Market data
            provider: Target LLM provider

        Returns:
            MarketPrompts with summary and both prompts
        """
        summary = cls.build_market_summary(market)

        if provider == PromptProvider.GPT:
            standard = cls.build_gpt_standard(market)
            deep = cls.build_gpt_deep(market)
        elif provider == PromptProvider.GEMINI:
            standard = cls.build_gemini_standard(market)
            deep = cls.build_gemini_deep(market)
        elif provider == PromptProvider.GROK:
            standard = cls.build_grok_standard(market)
            deep = cls.build_grok_deep(market)
        else:
            raise ValueError(f"Unsupported provider: {provider}")

        return MarketPrompts(
            market_summary=summary,
            standard_prompt=standard,
            deep_prompt=deep,
        )

    @classmethod
    def build_all_prompts(cls, market: Market) -> dict[PromptProvider, MarketPrompts]:
        """Build prompts for all providers."""
        return {
            provider: cls.build_prompts(market, provider)
            for provider in PromptProvider
        }
