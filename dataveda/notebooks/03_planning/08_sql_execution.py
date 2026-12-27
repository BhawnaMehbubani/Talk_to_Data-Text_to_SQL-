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

# COMMAND ----------

from app.engine.planner import template_plan
from app.engine.sql import execute_sql

frame, profile = load("ecommerce_orders")
frames = {"ecommerce_orders": frame}
profiles = {"ecommerce_orders": profile}

for question in ["Total revenue by category", "Average revenue by region",
                 "Monthly revenue trend"]:
    plan = template_plan(question, profiles)
    rows, truncated = execute_sql(plan.sql, plan.parameters, frames, settings)
    print(f"\n{question}\n{rows.head(12).to_string(index=False)}")

# COMMAND ----------

plan = template_plan("Total revenue by category", profiles)
rows, truncated = execute_sql(plan.sql, plan.parameters, frames, settings)
assert abs(rows["value"].sum() - frame["revenue"].sum()) < 0.01
assert not truncated

small = settings.model_copy(update={"max_result_rows": 2})
rows, truncated = execute_sql('SELECT order_id FROM ecommerce_orders', [], frames, small)
assert len(rows) == 2 and truncated

tiny = settings.model_copy(update={"sql_max_vm_instructions": 1000})
try:
    execute_sql("SELECT COUNT(*) AS n FROM ecommerce_orders a "
                "JOIN ecommerce_orders b ON a.order_id <> b.order_id", [], frames, tiny)
except ValueError as error:
    print("Stopped as expected:", error)
else:
    raise AssertionError("The work limit was not applied")
print("SQL execution checks passed")
