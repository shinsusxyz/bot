"""Unified LLM client with provider-agnostic interface."""

import logging
from typing import Optional

from src.config import get_settings, LLMProvider
from src.llm.providers.base import BaseLLMProvider, LLMResponse
from src.llm.providers.openai import OpenAIProvider
from src.llm.providers.anthropic import AnthropicProvider
from src.polymarket.models import Market
from src.prompts.builder import PromptBuilder

logger = logging.getLogger(__name__)

# Re-export LLMResponse for convenience
__all__ = ["LLMClient", "LLMResponse", "get_llm_client"]


class LLMClient:
    """
    Unified LLM client that can work with multiple providers.

    Provides a simple interface for generating market analysis
    regardless of the underlying LLM provider.
    """

    def __init__(self, provider: BaseLLMProvider):
        """
        Initialize with a specific provider.

        Args:
            provider: LLM provider instance
        """
        self.provider = provider

    @classmethod
    def from_config(cls) -> "LLMClient":
        """
        Create LLM client from application configuration.

        Returns:
            Configured LLMClient instance
        """
        settings = get_settings()
        settings.validate_llm_config()

        if settings.llm_provider == LLMProvider.OPENAI:
            provider = OpenAIProvider(
                api_key=settings.openai_api_key,  # type: ignore
                model=settings.openai_model,
            )
        elif settings.llm_provider == LLMProvider.ANTHROPIC:
            provider = AnthropicProvider(
                api_key=settings.anthropic_api_key,  # type: ignore
                model=settings.anthropic_model,
            )
        else:
            raise ValueError(f"Unsupported LLM provider: {settings.llm_provider}")

        return cls(provider)

    async def analyze_market(
        self,
        market: Market,
        mode: str = "standard",
        custom_instructions: Optional[str] = None,
    ) -> LLMResponse:
        """
        Analyze a market and return full analysis with TL;DR.

        Args:
            market: Market data to analyze
            mode: 'standard' or 'deep' for research depth
            custom_instructions: Optional additional instructions

        Returns:
            LLMResponse with full_text and tldr_text
        """
        # Build the analysis prompt
        full_prompt = PromptBuilder.build_analysis_request(
            market=market,
            mode=mode,
            custom_instructions=custom_instructions,
        )

        # Build TL;DR extraction prompt
        tldr_prompt = PromptBuilder.build_tldr_extraction_prompt("", market)

        # Generate analysis with TL;DR
        response = await self.provider.generate_with_tldr(
            full_prompt=full_prompt,
            tldr_prompt=tldr_prompt,
        )

        return response

    async def generate_prompts_only(self, market: Market) -> dict[str, str]:
        """
        Generate prompts without calling LLM (for user to copy/paste).

        Args:
            market: Market data

        Returns:
            Dict with 'standard' and 'deep' prompt keys
        """
        prompts = PromptBuilder.build_prompts(market)

        return {
            "standard": prompts.standard_prompt,
            "deep": prompts.deep_research_prompt,
            "summary": prompts.market_summary,
        }

    async def quick_analysis(self, market: Market) -> LLMResponse:
        """
        Generate a quick analysis (shorter, faster).

        Args:
            market: Market data

        Returns:
            LLMResponse with analysis
        """
        return await self.analyze_market(market, mode="standard")

    async def deep_analysis(self, market: Market) -> LLMResponse:
        """
        Generate a deep research analysis (more thorough).

        Args:
            market: Market data

        Returns:
            LLMResponse with analysis
        """
        return await self.analyze_market(market, mode="deep")

    async def close(self) -> None:
        """Close provider connections."""
        await self.provider.close()


# Singleton client instance
_llm_client: Optional[LLMClient] = None


def get_llm_client() -> LLMClient:
    """
    Get or create the global LLM client instance.

    Returns:
        LLMClient instance
    """
    global _llm_client
    if _llm_client is None:
        _llm_client = LLMClient.from_config()
    return _llm_client


async def close_llm_client() -> None:
    """Close the global LLM client."""
    global _llm_client
    if _llm_client is not None:
        await _llm_client.close()
        _llm_client = None
