"""Local, best-effort detection and masking of personal data."""

import re
from collections.abc import Callable
from datetime import datetime
from functools import lru_cache

import pandas as pd

ENTITIES = ["EMAIL_ADDRESS", "PHONE_NUMBER", "US_SSN", "CREDIT_CARD", "PERSON"]
MIN_SCORE = 0.7
CHUNK_CHARS = 10_000
BATCH_SIZE = 80
MASK = "[MASKED]"
DIRECT_PII_TOKENS = {"email", "phone", "mobile", "ssn", "address", "name", "passport"}

# 7 to 15 digits with common phone separators (broad on purpose).
PHONE_REGEX = r"(?<![\w.])\+?\(?\d(?:[\s().-]{0,2}\d){6,14}(?!\w)"
SSN_REGEX = r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"
_ISO_DATE = re.compile(
    r"(?<![\d-])\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?(?![\d-])"
)


def blank_iso_dates(text: str) -> str:
    """Hide valid ISO dates from the phone pattern, keeping character positions."""

    def hide(match: re.Match) -> str:
        try:
            datetime.fromisoformat(match.group())
        except ValueError:
            return match.group()
        return "|" * len(match.group())

    return _ISO_DATE.sub(hide, text)


def is_direct_pii(column: str) -> bool:
    """True if the column name itself says it holds personal data."""
    return "credit_card" in column or bool(DIRECT_PII_TOKENS & set(column.split("_")))


@lru_cache(maxsize=1)
def _engines() -> tuple:
    """Build the Presidio engines once. Returns (analyzer, anonymizer, mode)."""
    import spacy
    from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
    from presidio_analyzer.nlp_engine import NlpEngineProvider, SpacyNlpEngine
    from presidio_anonymizer import AnonymizerEngine

    class DateAwarePhoneRecognizer(PatternRecognizer):
        def analyze(self, text, entities, nlp_artifacts=None, regex_flags=None):
            return super().analyze(
                blank_iso_dates(text), entities, nlp_artifacts, regex_flags
            )

    class BlankNlpEngine(SpacyNlpEngine):
        def __init__(self) -> None:
            super().__init__(models=[{"lang_code": "en", "model_name": "blank"}])
            self.nlp = {"en": spacy.blank("en")}

    if spacy.util.is_package("en_core_web_sm"):
        mode = "en_core_web_sm"
        engine = NlpEngineProvider(nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": mode}],
        }).create_engine()
    else:
        mode, engine = "patterns_only", BlankNlpEngine()

    analyzer = AnalyzerEngine(nlp_engine=engine, supported_languages=["en"])
    analyzer.registry.remove_recognizer("PhoneRecognizer")
    analyzer.registry.add_recognizer(DateAwarePhoneRecognizer(
        supported_entity="PHONE_NUMBER",
        patterns=[Pattern("broad phone", PHONE_REGEX, 0.75)],
    ))
    analyzer.registry.add_recognizer(PatternRecognizer(
        supported_entity="US_SSN", patterns=[Pattern("ssn", SSN_REGEX, 0.85)],
    ))
    return analyzer, AnonymizerEngine(), mode


def engine_mode() -> str:
    """Which detection engine is active."""
    return _engines()[2]


def _analyze(text: str) -> list:
    analyzer = _engines()[0]
    return analyzer.analyze(
        text=text, language="en", entities=ENTITIES, score_threshold=MIN_SCORE
    )


def scan(text: str) -> set[str]:
    """Return the kinds of personal data found."""
    found: set[str] = set()
    for start in range(0, len(text), CHUNK_CHARS):
        found |= {r.entity_type for r in _analyze(text[start : start + CHUNK_CHARS])}
    return found


def redact(text: str) -> str:
    """Replace detected personal data, one chunk at a time.

    A value that straddles a chunk boundary can be missed.
    """
    anonymizer = _engines()[1]
    pieces = []
    for start in range(0, len(text), CHUNK_CHARS):
        chunk = text[start : start + CHUNK_CHARS]
        pieces.append(anonymizer.anonymize(text=chunk, analyzer_results=_analyze(chunk)).text)
    return "".join(pieces)


def mask_columns(
    frame: pd.DataFrame, date_columns: set[str],
    scanner: Callable[[str], set[str]] = scan,
) -> tuple[pd.DataFrame, set[str]]:
    """Mask every value of any column that holds personal data."""
    result = frame.copy()
    masked: set[str] = set()
    for name in frame.columns:
        series = frame[name]
        sensitive = is_direct_pii(name)  # [Enhancement] numeric columns included
        if not sensitive and name not in date_columns and series.dtype == object:
            values = [str(v) for v in series.dropna().unique()]
            sensitive = any(
                scanner(" | ".join(values[i : i + BATCH_SIZE]))
                for i in range(0, len(values), BATCH_SIZE)
            )
        if sensitive:
            result[name] = series.astype(object).map(
                lambda v: None if pd.isna(v) else MASK
            ).astype(object)
            masked.add(name)
    return result, masked
