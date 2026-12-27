"""Trusted statistical operations. The model chooses one; it never writes code."""

import numpy as np
import pandas as pd
from scipy import stats

from app.core.config import Settings
from app.engine.models import OpParams, Plan


def _column(frame: pd.DataFrame, name: str | None, role: str, numeric: bool = False) -> str:
    if not name or name not in frame.columns:
        raise ValueError(f"A valid {role} column is required")
    if numeric and not pd.api.types.is_numeric_dtype(frame[name]):
        raise ValueError(f"The {role} column must be numeric")
    return name


def distribution(frame: pd.DataFrame, p: OpParams) -> pd.DataFrame:
    measure = _column(frame, p.measure, "measure", numeric=True)
    values = frame[measure].dropna()
    if values.empty:
        raise ValueError("There are no values to describe")
    counts, edges = np.histogram(values, bins=p.bins)
    return pd.DataFrame({"bin_start": edges[:-1], "bin_end": edges[1:], "count": counts})


def outliers_iqr(frame: pd.DataFrame, p: OpParams) -> pd.DataFrame:
    measure = _column(frame, p.measure, "measure", numeric=True)
    values = frame[measure].dropna()
    q1, q3 = values.quantile(0.25), values.quantile(0.75)
    spread = q3 - q1
    found = values[(values < q1 - 1.5 * spread) | (values > q3 + 1.5 * spread)]
    deviation = values.std()
    z = (found - values.mean()) / deviation if deviation > 0 else found * 0
    rows = pd.DataFrame(
        {"analysis_row": found.index + 1, measure: found.values, "z_score": z.values}
    )
    return rows.sort_values("z_score", ascending=False, ignore_index=True)


def correlation(frame: pd.DataFrame, p: OpParams) -> tuple[pd.DataFrame, dict]:
    first = _column(frame, p.measure, "measure", numeric=True)
    second = _column(frame, p.other, "other", numeric=True)
    if first == second:
        raise ValueError("Choose two different columns")
    pairs = frame[[first, second]].dropna()
    if len(pairs) < 3 or pairs[first].nunique() < 2 or pairs[second].nunique() < 2:
        raise ValueError("At least three varying observations are required")
    r, p_value = stats.pearsonr(pairs[first], pairs[second])
    info = {"r": float(r), "p": float(p_value), "n": len(pairs)}
    return pairs.reset_index(drop=True), info  # statistics use every pair


def segment_share(frame: pd.DataFrame, p: OpParams) -> pd.DataFrame:
    dimension = _column(frame, p.dimension, "dimension")
    measure = _column(frame, p.measure, "measure", numeric=True)
    totals = frame.groupby(dimension)[measure].sum(min_count=1).dropna()
    if totals.empty or totals.sum() == 0 or (totals < 0).any():
        raise ValueError("Shares need non-negative values with a positive total")
    rows = totals.sort_values(ascending=False).reset_index(name="value")
    rows["share"] = rows["value"] / rows["value"].sum()
    return rows


def churn_rate_by(frame: pd.DataFrame, p: OpParams) -> pd.DataFrame:
    dimension = _column(frame, p.dimension, "dimension")
    measure = _column(frame, p.measure, "measure", numeric=True)
    if not frame[measure].dropna().isin([0, 1]).all():
        raise ValueError("The churn column must contain only 0 and 1")
    grouped = frame.dropna(subset=[measure]).groupby(dimension)[measure]
    rows = grouped.agg(churn_rate="mean", observations="size").reset_index()
    return rows.sort_values("churn_rate", ascending=False, ignore_index=True)


def _monthly(frame: pd.DataFrame, p: OpParams) -> pd.DataFrame:
    date = _column(frame, p.date, "date")
    measure = _column(frame, p.measure, "measure", numeric=True)
    data = frame.dropna(subset=[date, measure])
    month = data[date].astype(str).str[:7].rename("month")
    rows = data.groupby(month)[measure].sum().sort_index().reset_index(name="value")
    previous = rows["value"].shift()
    rows["pct_change"] = (rows["value"] - previous) / previous.where(previous != 0) * 100
    return rows


def period_compare(frame: pd.DataFrame, p: OpParams) -> pd.DataFrame:
    """The last two months that have data (they may not be consecutive)."""
    rows = _monthly(frame, p)
    if len(rows) < 2:
        raise ValueError("Two observed months are required")
    return rows.tail(2).reset_index(drop=True)


def cohort_retention(frame: pd.DataFrame, p: OpParams) -> pd.DataFrame:
    date = _column(frame, p.date, "date")
    customer = _column(frame, p.customer, "customer")
    data = frame.dropna(subset=[date, customer])
    if not data[customer].duplicated().any():
        raise ValueError("Repeated customer observations are required")
    when = pd.to_datetime(data[date].astype(str).str[:10])
    data = pd.DataFrame(
        {"customer": data[customer], "index": when.dt.year * 12 + when.dt.month - 1,
         "month": when.dt.strftime("%Y-%m")}
    )
    first = data.groupby("customer")["index"].transform("min")
    data["month_age"] = data["index"] - first
    data["cohort"] = data.groupby("customer")["month"].transform("min")
    active = data.groupby(["cohort", "month_age"])["customer"].nunique()
    sizes = active.xs(0, level="month_age")
    rows = active.reset_index(name="active")
    rows["retention"] = rows["active"] / rows["cohort"].map(sizes)
    return rows


OPERATIONS = {
    "distribution": (distribution, "count"),
    "outliers_iqr": (outliers_iqr, "raw"),
    "correlation": (correlation, "raw"),
    "segment_share": (segment_share, "sum"),
    "churn_rate_by": (churn_rate_by, "rate"),
    "trend_growth": (_monthly, "sum"),
    "period_compare": (period_compare, "sum"),
    "cohort_retention": (cohort_retention, "rate"),
}


def run_op(
    plan: Plan, frames: dict[str, pd.DataFrame], settings: Settings
) -> tuple[pd.DataFrame, dict, bool]:
    """Run an allowlisted operation. Returns (rows, extra statistics, truncated)."""
    if plan.kind != "python" or plan.op not in OPERATIONS or plan.params is None:
        raise ValueError("Not a supported operation")
    if plan.params.table not in frames:
        raise ValueError("Unknown table")
    function, aggregation = OPERATIONS[plan.op]
    result = function(frames[plan.params.table], plan.params)
    rows, info = result if isinstance(result, tuple) else (result, {})
    limit = settings.max_result_rows
    info["aggregation"] = aggregation  # decided here, not by the model
    return rows.head(limit), info, len(rows) > limit
