"""Rule-based model routing. No model call is made to choose a model."""

import re

from app.core.config import Settings

# Assumed multi-step words; the other indicators come from the design.
_INDICATORS = (
    r"\bjoin(ed|ing)?\b", r"\bcohorts?\b", r"\bchurn(ed)?\b", r"\bgrowth\b",
    r"\b(compare[ds]?|comparison)\b", r"\b(then|after that|followed by)\b",
)
COMPLEX_THRESHOLD = 2


def complexity(question: str, tables: list[str]) -> int:
    """One point per indicator, plus one if two or more tables are named."""
    text = question.lower()
    score = sum(bool(re.search(pattern, text)) for pattern in _INDICATORS)
    named = [t for t in tables if t in text or t.replace("_", " ") in text]
    return score + (len(named) > 1)


def route(task: str, settings: Settings, question: str = "",
          tables: list[str] | None = None) -> str:
    """Return the model endpoint for a task."""
    if task in ("label_review", "classification", "narration"):
        return settings.llm_model_simple
    if task in ("repair", "export_synthesis"):
        return settings.llm_model_complex
    if task == "planning":
        if complexity(question, tables or []) >= COMPLEX_THRESHOLD:
            return settings.llm_model_complex
        return settings.llm_model_simple
    raise ValueError(f"Unknown task: {task}")
