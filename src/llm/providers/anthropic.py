"""Anthropic Claude LLM provider implementation."""

import logging
from typing import Optional

from anthropic import AsyncAnthropic

from src.llm.providers.base import BaseLLMProvider, LLMResponse

logger = logging.getLogger(__name__)


class AnthropicProvider(BaseLLMProvider):
    """Anthropic Claude API provider."""

    provider_name = "anthropic"

    def __init__(self, api_key: str, model: str = "claude-3-opus-20240229"):
        """
        Initialize Anthropic provider.

        Args:
            api_key: Anthropic API key
            model: Model name to use
        """
        self.api_key = api_key
        self.model = model
        self.client = AsyncAnthropic(api_key=api_key)

    async def generate_analysis(
        self,
        prompt: str,
        max_tokens: int = 4000,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """Generate analysis using Claude."""
        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=(
                    "You are an expert prediction market analyst. "
                    "Provide thorough, balanced analysis based on available data. "
                    "Distinguish clearly between facts and interpretations. "
                    "Never fabricate information."
                ),
                messages=[{"role": "user", "content": prompt}],
            )

            content = ""
            for block in response.content:
                if hasattr(block, "text"):
                    content += block.text

            full_text, tldr_text = self._extract_tldr_from_response(content)

            return LLMResponse(
                full_text=full_text,
                tldr_text=tldr_text,
                model=self.model,
                provider=self.provider_name,
                prompt_tokens=response.usage.input_tokens,
                completion_tokens=response.usage.output_tokens,
                total_tokens=response.usage.input_tokens + response.usage.output_tokens,
            )

        except Exception as e:
            logger.error(f"Anthropic API error: {e}")
            return LLMResponse(
                full_text="",
                tldr_text="",
                model=self.model,
                provider=self.provider_name,
                error=str(e),
            )

    async def generate_with_tldr(
        self,
        full_prompt: str,
        tldr_prompt: str,
        max_tokens: int = 4000,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """Generate full analysis and then TL;DR."""
        try:
            # First, generate full analysis
            full_response = await self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=(
                    "You are an expert prediction market analyst. "
                    "Provide thorough, balanced analysis based on available data. "
                    "Distinguish clearly between facts and interpretations."
                ),
                messages=[{"role": "user", "content": full_prompt}],
            )

            full_text = ""
            for block in full_response.content:
                if hasattr(block, "text"):
                    full_text += block.text

            prompt_tokens = full_response.usage.input_tokens
            completion_tokens = full_response.usage.output_tokens

            # Then generate TL;DR based on full analysis
            tldr_response = await self.client.messages.create(
                model=self.model,
                max_tokens=1000,
                system="You are an expert at summarizing complex analysis into concise bullet points.",
                messages=[{"role": "user", "content": f"{tldr_prompt}\n\n{full_text}"}],
            )

            tldr_text = ""
            for block in tldr_response.content:
                if hasattr(block, "text"):
                    tldr_text += block.text

            prompt_tokens += tldr_response.usage.input_tokens
            completion_tokens += tldr_response.usage.output_tokens

            return LLMResponse(
                full_text=full_text,
                tldr_text=tldr_text,
                model=self.model,
                provider=self.provider_name,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
            )

        except Exception as e:
            logger.error(f"Anthropic API error: {e}")
            return LLMResponse(
                full_text="",
                tldr_text="",
                model=self.model,
                provider=self.provider_name,
                error=str(e),
            )

    async def close(self) -> None:
        """Close the client."""
        await self.client.close()
