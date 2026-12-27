"""Token counting and cost estimates."""

import math
from functools import lru_cache
from pathlib import Path

import yaml

MESSAGE_OVERHEAD = 4  # estimated extra tokens per chat message
PRICING_FILE = Path(__file__).with_name("pricing.yaml")


@lru_cache(maxsize=1)
def load_prices() -> dict:
    return yaml.safe_load(PRICING_FILE.read_text(encoding="utf-8"))["models"]


@lru_cache(maxsize=1)
def _encoding():
    """The tokenizer, or None if it cannot be loaded (it may need a download)."""
    try:
        import tiktoken

        return tiktoken.get_encoding("o200k_base")
    except Exception:
        return None


def count_tokens(messages: list[dict]) -> tuple[int, bool]:
    """Return (input tokens, True if only approximate)."""
    encoding = _encoding()
    total = 0
    for message in messages:
        text = message["content"]
        total += MESSAGE_OVERHEAD + (
            len(encoding.encode(text)) if encoding else math.ceil(len(text) / 4)
        )
    return total, encoding is None


def cost(model: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
    prices = load_prices()
    if model not in prices:
        raise ValueError(f"No price is configured for {model}")
    rate = prices[model]
    return (
        (input_tokens - cached_tokens) * rate["input"]
        + cached_tokens * rate["cached"]
        + output_tokens * rate["output"]
    ) / 1_000_000
