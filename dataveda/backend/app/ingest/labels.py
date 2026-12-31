"""Find category labels that may be spelling variants of each other."""

from collections.abc import Callable
from difflib import SequenceMatcher
from itertools import combinations
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from app.guardrails.pii import is_direct_pii, redact

MAX_UNIQUE_LABELS = 500
MAX_LABEL_CHARS = 120
SIMILARITY = 0.85
MIN_FUZZY_CHARS = 5
ID_SUFFIXES = ("_id", "_key", "_code")


def skip_reason(
    name: str, series: pd.Series, date_columns: set[str], masked: set[str],
    redactor: Callable[[str], str] = redact,
) -> str | None:
    """Why a column may not be sent for label review, or None if it may."""
    if series.dtype != object:
        return "not text"
    if name in date_columns:
        return "date column"
    if name in masked or is_direct_pii(name):
        return "personal data"
    if name.endswith(ID_SUFFIXES):
        return "identifier"
    labels = [str(value) for value in series.dropna().unique()]
    if len(labels) < 2:
        return "fewer than two labels"
    if len(labels) > MAX_UNIQUE_LABELS:
        return "too many labels"
    if any(len(label) > MAX_LABEL_CHARS for label in labels):
        return "label too long"
    if any(redactor(label) != label for label in labels):
        return "redaction changed a label"
    return None


def comparison_form(label: str) -> str:
    """Ignore case and repeated spaces when comparing."""
    return " ".join(label.split()).casefold()


def similar(first: str, second: str) -> bool:
    """Equal after normalizing, or close enough and long enough."""
    a, b = comparison_form(first), comparison_form(second)
    if a == b:
        return True
    if min(len(a), len(b)) < MIN_FUZZY_CHARS:
        return False
    return SequenceMatcher(None, a, b).ratio() >= SIMILARITY


def similar_pairs(labels: list[str]) -> list[tuple[str, str]]:
    """All candidate pairs. At most 500 labels, so comparing each pair is fine."""
    return [(a, b) for a, b in combinations(labels, 2) if similar(a, b)]


MAX_GROUP_LABELS = 30
LABEL_SYSTEM = (
    "Merge only variants of the same thing: different case, spacing or a typing "
    "mistake. Check every listed id and include all that are such variants. Use the "
    "most common correct spelling as canonical. Use only the given ids."
)


class Merge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    labels: list[int] = Field(min_length=2, max_length=MAX_GROUP_LABELS)
    canonical: int
    confidence: Literal["high", "uncertain"]


class LabelReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merges: list[Merge] = Field(max_length=MAX_GROUP_LABELS)


def group_labels(labels: list[str]) -> list[list[str]]:
    """Connected groups of similar labels (A-B and B-C put A, B and C together)."""
    neighbours: dict[str, set[str]] = {label: set() for label in labels}
    for a, b in similar_pairs(labels):
        neighbours[a].add(b)
        neighbours[b].add(a)
    seen: set[str] = set()
    groups = []
    for label in labels:
        if label in seen or not neighbours[label]:
            continue
        group, waiting = set(), [label]
        while waiting:
            current = waiting.pop()
            if current not in group:
                group.add(current)
                waiting.extend(neighbours[current])
        seen |= group
        groups.append([item for item in labels if item in group])
    return groups


def validate_merges(review: LabelReview, group: list[str]) -> dict[str, str]:
    """Return old label -> canonical label for the merges that pass every check."""
    replacements: dict[str, str] = {}
    used: set[int] = set()
    for merge in review.merges:
        ids = merge.labels
        if (
            merge.confidence != "high"
            or len(set(ids)) != len(ids)
            or not all(0 <= i < len(group) for i in ids)
            or merge.canonical not in ids
            or used & set(ids)
        ):
            continue
        canonical = group[merge.canonical]
        if not all(similar(group[i], canonical) for i in ids):
            continue
        used |= set(ids)
        replacements.update({group[i]: canonical for i in ids if i != merge.canonical})
    return replacements


def review_column(
    series: pd.Series, table: str, column: str,
    reviewer: Callable[[dict], LabelReview],
) -> tuple[pd.Series, list[dict], list[dict]]:
    """Return the new column, the changes made and the groups left unresolved."""
    counts = series.value_counts()
    labels = [str(value) for value in series.dropna().unique()]
    replacements: dict[str, str] = {}
    unresolved: list[dict] = []
    for group in group_labels(labels):
        if len(group) > MAX_GROUP_LABELS:
            unresolved.append({"column": column, "reason": "group too large"})
            continue
        payload = {
            "table": table, "column": column,
            "labels": [
                {"id": i, "label": label, "rows": int(counts[label])}
                for i, label in enumerate(group)
            ],
        }
        try:
            accepted = validate_merges(reviewer(payload), group)
        except Exception as error:  # any failure must leave the data unchanged
            unresolved.append(
                {"column": column, "reason": f"review failed: {type(error).__name__}"}
            )
            continue
        if not accepted:
            unresolved.append({"column": column, "reason": "no safe merge"})
        else:
            left = [l for l in group if l not in accepted and l not in accepted.values()]
            if left:
                unresolved.append(
                    {"column": column,
                     "reason": f"{len(left)} similar label(s) left separate"})
        replacements.update(accepted)
    changes = []
    for canonical in dict.fromkeys(replacements.values()):
        originals = [old for old, new in replacements.items() if new == canonical]
        rows = [{"label": old, "rows": int(counts[old])} for old in originals]
        changes.append({
            "column": column, "canonical": canonical, "originals": rows,
            "affected_rows": sum(item["rows"] for item in rows),
        })
    return series.replace(replacements), changes, unresolved


def review_labels(dataset, reviewer, model: str, redactor=redact) -> None:
    """Merge validated labels in `tables` only. `before_tables` keeps originals."""
    for table, frame in dataset.tables.items():
        profile = dataset.health[table]
        dates = set(profile["date_columns"])
        masked = set(profile["masked_columns"])
        report = {"model": model, "changes": [], "unresolved": [], "skipped": []}
        for column in list(frame.columns):
            if skip_reason(column, frame[column], dates, masked, redactor):
                report["skipped"].append(column)
                continue
            frame[column], changes, unresolved = review_column(
                frame[column], table, column, reviewer
            )
            report["changes"] += changes
            report["unresolved"] += unresolved
        profile["label_cleaning"] = report