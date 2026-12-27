"""Before/after comparison: the same plan on data before and after cleaning."""

import json
import re

import pandas as pd

from app.core.config import Settings
from app.engine.findings import aggregation_for_sql, choose_axes, compute_findings
from app.engine.models import Plan
from app.engine.service import Execution, execute_plan

_UNSTABLE = re.compile(r"\brandom\s*\(|'now'|\bcurrent_(date|time|timestamp)\b", re.IGNORECASE)


def _canonical(rows: pd.DataFrame) -> list[str]:
    """Order-independent row text at 10 significant digits. Duplicates are kept."""

    def show(value: object) -> str | None:
        if pd.isna(value):
            return None
        return format(value, ".10g") if isinstance(value, float) else str(value)

    return sorted(
        json.dumps([show(v) for v in row]) for row in rows.itertuples(index=False, name=None)
    )


def _top_group(rows: pd.DataFrame, aggregation: str) -> str | None:
    """The single highest group, only when that is a meaningful question."""
    x, y, _ = choose_axes(rows)
    if aggregation == "raw" or x is None or y is None or rows[y].dropna().empty:
        return None
    if rows[x].duplicated().any() or (rows[y] == rows[y].max()).sum() != 1:
        return None
    return str(rows.loc[rows[y].idxmax(), x])


def quality_impact(
    result: Execution, before_tables: dict[str, pd.DataFrame], settings: Settings
) -> dict:
    """Never raises: a failed comparison must not discard the main answer."""
    plan: Plan = result.plan
    if plan.kind == "metadata" or not before_tables:
        return {"status": "unavailable", "reason": "no data-row query or baseline"}
    if plan.sql and _UNSTABLE.search(plan.sql):
        return {"status": "unavailable", "reason": "random or current-time query"}
    try:
        before = execute_plan(plan.model_copy(deep=True), before_tables, settings)
        if set(before.rows.columns) != set(result.rows.columns):
            return {"status": "unavailable", "reason": "result columns differ"}
        old, new = before.rows[list(result.rows.columns)], result.rows
        aggregation = (
            aggregation_for_sql(plan.sql) if plan.kind == "sql"
            else result.info.get("aggregation", "raw")
        )
        partial = result.truncated or before.truncated
        tops = None if partial else (_top_group(old, aggregation), _top_group(new, aggregation))
        return {
            "status": "partial" if partial else "available",
            "changed": _canonical(old) != _canonical(new),
            "before_rows": old.to_dict("records"),
            "after_rows": new.to_dict("records"),
            "before_findings": compute_findings(old, aggregation, before.info),
            "after_findings": compute_findings(new, aggregation, result.info),
            "highest_changed": (
                {"before": tops[0], "after": tops[1]}
                if tops and all(tops) and tops[0] != tops[1] else None
            ),
        }
    except ValueError as error:
        return {"status": "unavailable", "reason": str(error)[:180]}
