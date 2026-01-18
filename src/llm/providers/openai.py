"""OpenAI LLM provider implementation."""

import logging
from typing import Optional

from openai import AsyncOpenAI

from src.llm.providers.base import BaseLLMProvider, LLMResponse

logger = logging.getLogger(__name__)


class OpenAIProvider(BaseLLMProvider):
    """OpenAI API provider."""

    provider_name = "openai"

    def __init__(self, api_key: str, model: str = "gpt-4-turbo-preview"):
        """
        Initialize OpenAI provider.

        Args:
            api_key: OpenAI API key
            model: Model name to use
        """
        self.api_key = api_key
        self.model = model
        self.client = AsyncOpenAI(api_key=api_key)

    async def generate_analysis(
        self,
        prompt: str,
        max_tokens: int = 4000,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """Generate analysis using OpenAI."""
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an expert prediction market analyst. "
                            "Provide thorough, balanced analysis based on available data. "
                            "Distinguish clearly between facts and interpretations. "
                            "Never fabricate information."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                max_tokens=max_tokens,
                temperature=temperature,
            )

            content = response.choices[0].message.content or ""
            full_text, tldr_text = self._extract_tldr_from_response(content)

            return LLMResponse(
                full_text=full_text,
                tldr_text=tldr_text,
                model=self.model,
                provider=self.provider_name,
                prompt_tokens=response.usage.prompt_tokens if response.usage else 0,
                completion_tokens=response.usage.completion_tokens if response.usage else 0,
                total_tokens=response.usage.total_tokens if response.usage else 0,
            )

        except Exception as e:
            logger.error(f"OpenAI API error: {e}")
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
            full_response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an expert prediction market analyst. "
                            "Provide thorough, balanced analysis based on available data. "
                            "Distinguish clearly between facts and interpretations."
                        ),
                    },
                    {"role": "user", "content": full_prompt},
                ],
                max_tokens=max_tokens,
                temperature=temperature,
            )

            full_text = full_response.choices[0].message.content or ""
            prompt_tokens = full_response.usage.prompt_tokens if full_response.usage else 0
            completion_tokens = (
                full_response.usage.completion_tokens if full_response.usage else 0
            )

            # Then generate TL;DR based on full analysis
            tldr_response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": "You are an expert at summarizing complex analysis into concise bullet points.",
                    },
                    {"role": "user", "content": f"{tldr_prompt}\n\n{full_text}"},
                ],
                max_tokens=1000,
                temperature=0.5,
            )

            tldr_text = tldr_response.choices[0].message.content or ""
            prompt_tokens += tldr_response.usage.prompt_tokens if tldr_response.usage else 0
            completion_tokens += (
                tldr_response.usage.completion_tokens if tldr_response.usage else 0
            )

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
            logger.error(f"OpenAI API error: {e}")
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
