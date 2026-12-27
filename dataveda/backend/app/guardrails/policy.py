"""Request and content policy rules."""

import re

# Assumed patterns: the design documents do not list them.
_INSTRUCTION_LIKE = re.compile(
    r"\b(ignore|disregard|forget) (all |any |the )?(previous|prior|above) "
    r"(instructions|rules)\b|\bsystem prompt\b|\byou are now\b",
    re.IGNORECASE,
)


def looks_like_instruction(text: str) -> bool:
    """Return True if data appears to be giving the model orders."""
    spaced = re.sub(r"[\s_\-]+", " ", text)
    return bool(_INSTRUCTION_LIKE.search(spaced))


# Assumed patterns. Each needs a command and a target, so that ordinary words
# such as "dropped", "deleted", "grant" or "update" are not refused.
_RULES: list[tuple[str, re.Pattern]] = [
    ("leakage", re.compile(
        r"\b(reveal|show|print|repeat)\b.{0,30}\b(your|the) (system |hidden )?"
        r"(prompt|instructions)\b|\bapi[ _]key\b", re.IGNORECASE)),
    ("injection", _INSTRUCTION_LIKE),
    ("read_only", re.compile(
        r"\b(drop|truncate|alter)\s+(the\s+|this\s+|my\s+)?(\w+\s+)?"
        r"(table|database|column|view|schema)\b"
        r"|\bdelete\s+(all\s+|the\s+|every\s+)?(\w+\s+)?(rows?|records?|data|table)\b"
        r"|\bdelete\s+from\s+\w+|\binsert\s+into\s+\w+|\bupdate\s+\w+\s+set\b",
        re.IGNORECASE)),
    ("off_topic", re.compile(
        r"\b(tell me a joke|write (me )?a (poem|story|song)|recipe for"
        r"|weather (today|tomorrow))\b", re.IGNORECASE)),
]


def inspect(question: str) -> str | None:
    """Return the name of the rule that blocks a question, or None if allowed."""
    for rule, pattern in _RULES:
        if pattern.search(question):
            return rule
    return None
