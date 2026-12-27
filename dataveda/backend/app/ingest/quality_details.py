"""Bounded, protected evidence for each data-quality issue."""

from collections.abc import Callable

MAX_LOCATIONS = 50
MAX_VALUE_CHARS = 300
MAX_KEY_CHARS = 120
MASK = "[MASKED]"


class QualityDetails:
    """Counts every problem but keeps only a few example locations."""

    def __init__(self) -> None:
        self._issues: dict[str, dict] = {}

    def add(
        self, issue: str, row: int | None, column: str | None, value: object = None,
        note: str = "", retained_row: int | None = None, key: dict | None = None,
    ) -> None:
        """Record one problem. `row` is the 1-based original position."""
        entry = self._issues.setdefault(issue, {"total": 0, "columns": {}, "rows": []})
        entry["total"] += 1
        if column:
            entry["columns"][column] = entry["columns"].get(column, 0) + 1
        if len(entry["rows"]) < MAX_LOCATIONS:
            entry["rows"].append({
                "row": row, "column": column, "value": value, "note": note,
                "retained_row": retained_row, "key": key,
            })

    def finish(
        self, masked: set[str], original_names: dict[str, str],
        redact: Callable[[str], str],
    ) -> dict[str, dict]:
        """Return a protected copy. `redact` is required so it cannot be forgotten."""

        def protect(column: str | None, value: object, limit: int) -> str | None:
            if value is None:
                return None
            if column in masked:
                return MASK
            return redact(str(value))[:limit]

        result = {}
        for issue, entry in self._issues.items():
            rows = []
            for item in entry["rows"]:
                column = item["column"]
                key = item["key"]
                rows.append({
                    **item,
                    "value": protect(column, item["value"], MAX_VALUE_CHARS),
                    "original_column": redact(original_names[column]) if column else None,
                    "key": {k: protect(k, v, MAX_KEY_CHARS) for k, v in key.items()}
                    if key else None,
                })
            result[issue] = {
                "total": entry["total"], "columns": dict(entry["columns"]), "rows": rows,
            }
        return result
