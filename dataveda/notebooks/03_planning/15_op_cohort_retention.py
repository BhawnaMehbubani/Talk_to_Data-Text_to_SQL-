# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# dependencies = [
#   "-r ../../requirements.txt",
# ]
# ///
# MAGIC %pip install -r ../../requirements.txt

# COMMAND ----------

# MAGIC %restart_python

# COMMAND ----------

import sys
from pathlib import Path

ROOT = Path.cwd().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import json

from app.core.config import get_settings
from app.guardrails.pii import mask_columns, redact
from app.ingest.loader import (
    deduplicate, is_date_column, parse_values, read_csv, screen_cells,
)
from app.profile.service import profile_table, schema_context

settings = get_settings()


def load(name: str):
    """Ingest one fixture and return (protected rows, profile)."""
    content = (ROOT / "fixtures" / f"{name}.csv").read_bytes()
    table = read_csv(content, f"{name}.csv", settings)[name]
    unique = deduplicate(screen_cells(table.frame, settings))
    typed = parse_values(unique.frame)
    dates = {n for n in typed.frame.columns if is_date_column(n)}
    typed.frame, masked = mask_columns(typed.frame, dates)
    profile = profile_table(unique, typed, table.original_columns, table.primary_key,
                            masked, redact)
    return typed.frame, profile

import pandas as pd

from app.engine.models import OpParams, Plan
from app.engine.operations import run_op


def run(frames: dict, op: str, table: str, **params):
    plan = Plan(kind="python", op=op, params=OpParams(table=table, **params))
    rows, info, _ = run_op(plan, frames, settings)
    print(rows.head(12).to_string(index=False))
    print(info)
    return rows, info


def refused(frames: dict, op: str, table: str, **params) -> None:
    try:
        run(frames, op, table, **params)
    except ValueError as error:
        print("Refused:", error)
    else:
        raise AssertionError(f"{op} should have been refused")

# COMMAND ----------

frames = {"visits": pd.DataFrame({
    "customer": ["a", "b", "a", "c", "c"],
    "day": ["2025-01-03", "2025-01-09", "2025-02-01", "2025-02-11", "2025-04-02"],
})}
rows, _ = run(frames, "cohort_retention", "visits", date="day", customer="customer")
january = rows[rows["cohort"] == "2025-01"].set_index("month_age")["retention"]
assert january.to_dict() == {0: 1.0, 1: 0.5}
once = {"t": pd.DataFrame({"c": ["a", "b"], "d": ["2025-01-01", "2025-01-02"]})}
refused(once, "cohort_retention", "t", date="d", customer="c")
print("Cohort retention checks passed")
