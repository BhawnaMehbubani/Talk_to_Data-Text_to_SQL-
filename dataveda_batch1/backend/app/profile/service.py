"""Table profiles: schema, completeness, outliers and quality evidence."""

from collections.abc import Callable

import pandas as pd

from app.ingest.loader import Deduplicated, TypedTable
from app.ingest.quality_details import QualityDetails

Z_THRESHOLD = 3.0  # assumption: the documents do not give the z-score limit


def outlier_rows(series: pd.Series) -> dict[str, list[int]]:
    """0-based indexes of unusual values by the IQR and z-score rules."""
    values = series.dropna()
    if len(values) < 2:
        return {"iqr": [], "zscore": []}
    q1, q3 = values.quantile(0.25), values.quantile(0.75)
    spread = q3 - q1
    low, high = q1 - 1.5 * spread, q3 + 1.5 * spread
    iqr = values[(values < low) | (values > high)].index.tolist()
    deviation = values.std()
    zscore = (
        values[(values - values.mean()).abs() / deviation > Z_THRESHOLD].index.tolist()
        if deviation > 0 else []
    )
    return {"iqr": iqr, "zscore": zscore}


def column_schema(name: str, series: pd.Series, date_column: bool, masked: bool) -> dict:
    """Describe one column without exposing any row."""
    numeric = pd.api.types.is_numeric_dtype(series)
    present = series.dropna()
    stats = None
    if numeric and not masked and len(present):
        stats = {
            "min": float(present.min()), "max": float(present.max()),
            "mean": float(present.mean()),
        }
    return {
        "name": name, "type": "REAL" if numeric else "TEXT",
        "missing": int(series.isna().sum()), "unique": int(present.nunique()),
        "masked": masked, "date": date_column, "stats": stats,
        "unit": "USD" if numeric and ("revenue" in name or "mrr" in name) else None,
    }


def profile_table(
    unique: Deduplicated, typed: TypedTable, original_columns: list[str],
    primary_key: list[str], masked: set[str], redact: Callable[[str], str],
) -> dict:
    """Build the documented table profile."""
    from app.ingest.loader import is_date_column

    frame = typed.frame
    details = QualityDetails()

    def record(issue: str, index: int, column: str, value: object, note: str) -> None:
        key = {k: unique.frame[k].iloc[index] for k in primary_key} or None
        position = unique.positions[index]
        details.add(issue, position, column, value, note, position, key)

    for duplicate, retained in unique.duplicate_of.items():
        details.add("duplicates", duplicate, None, note="exact copy", retained_row=retained)
    for name in frame.columns:
        for index in frame.index[frame[name].isna()]:
            if pd.isna(unique.frame[name].iloc[index]):
                record("missing_values", index, name, None, "empty in source")
    for issue, found, note in (
        ("invalid_dates", typed.invalid_dates, "could not be parsed"),
        ("future_dates", typed.future_dates, "after today, kept"),
        ("type_inconsistencies", typed.type_errors, "not a number"),
    ):
        for name, indexes in found.items():
            for index in indexes:
                record(issue, index, name, unique.frame[name].iloc[index], note)
    outliers = {}
    for name in frame.columns:
        if pd.api.types.is_numeric_dtype(frame[name]) and name not in masked:
            found = outlier_rows(frame[name])
            outliers[name] = {rule: len(rows) for rule, rows in found.items()}
            for index in found["iqr"]:
                record("outliers", index, name, frame[name].iloc[index], "IQR rule, kept")

    cells = frame.size
    original_names = dict(zip(frame.columns, original_columns))
    quality = details.finish(masked, original_names, redact)
    return {
        "rows": len(frame), "source_rows": len(unique.codes),
        "columns": len(frame.columns),
        "completeness": round(100 * frame.notna().sum().sum() / cells, 2) if cells else 100.0,
        "duplicates": len(unique.duplicate_of),
        "schema": [
            column_schema(n, frame[n], is_date_column(n), n in masked) for n in frame.columns
        ],
        "masked_columns": sorted(masked),
        "date_columns": [n for n in frame.columns if is_date_column(n)],
        "issues": {issue: entry["total"] for issue, entry in quality.items()},
        "outliers": outliers,
        "quality_details": quality,
        "variants": [], "label_cleaning": None,  # filled by label review
    }


CONTEXT_FIELDS = ("name", "type", "stats", "masked", "unit", "date")


def schema_context(profiles: dict[str, dict]) -> dict:
    """What the planning model may see: names, types and aggregates. No rows."""
    return {
        "tables": [
            {
                "name": table,
                "rows": profile["rows"],
                "columns": [
                    {field: column[field] for field in CONTEXT_FIELDS}
                    for column in profile["schema"]
                ],
            }
            for table, profile in profiles.items()
        ]
    }
