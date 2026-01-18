"""Base LLM provider interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class LLMResponse:
    """Response from LLM provider."""

    full_text: str
    tldr_text: str
    model: str
    provider: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    generated_at: datetime = field(default_factory=datetime.utcnow)
    error: Optional[str] = None

    @property
    def is_success(self) -> bool:
        """Check if response was successful."""
        return self.error is None and bool(self.full_text)


class BaseLLMProvider(ABC):
    """Abstract base class for LLM providers."""

    provider_name: str = "base"

    @abstractmethod
    async def generate_analysis(
        self,
        prompt: str,
        max_tokens: int = 4000,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """
        Generate analysis from prompt.

        Args:
            prompt: The analysis prompt
            max_tokens: Maximum tokens in response
            temperature: Sampling temperature

        Returns:
            LLMResponse with analysis
        """
        pass

    @abstractmethod
    async def generate_with_tldr(
        self,
        full_prompt: str,
        tldr_prompt: str,
        max_tokens: int = 4000,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """
        Generate full analysis and TL;DR.

        Args:
            full_prompt: Prompt for full analysis
            tldr_prompt: Prompt for TL;DR (receives full analysis as context)
            max_tokens: Maximum tokens per response
            temperature: Sampling temperature

        Returns:
            LLMResponse with both full and tldr text
        """
        pass

    @abstractmethod
    async def close(self) -> None:
        """Close any open connections."""
        pass

    def _extract_tldr_from_response(self, text: str) -> tuple[str, str]:
        """
        Try to extract TL;DR section from combined response.

        Args:
            text: Full response text

        Returns:
            Tuple of (full_text, tldr_text)
        """
        # Look for common TL;DR section markers
        tldr_markers = [
            "## TL;DR",
            "### TL;DR",
            "**TL;DR**",
            "TL;DR:",
            "TLDR:",
            "# TL;DR",
        ]

        for marker in tldr_markers:
            if marker in text:
                parts = text.split(marker, 1)
                full_part = parts[0].strip()
                tldr_part = parts[1].strip() if len(parts) > 1 else ""

                # Clean up TL;DR (stop at next major section)
                for end_marker in ["## ", "### ", "# ", "---"]:
                    if end_marker in tldr_part:
                        tldr_part = tldr_part.split(end_marker)[0].strip()
                        break

                return full_part, f"## TL;DR\n{tldr_part}"

        # If no TL;DR marker found, return full text for both
        return text, ""
