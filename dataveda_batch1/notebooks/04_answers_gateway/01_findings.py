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

from app.engine.findings import (
    aggregation_for_sql, caveats, choose_axes, compute_findings,
)
from app.engine.planner import template_plan
from app.engine.service import execute_plan

frame, profile = load("ecommerce_orders")
frames = {"ecommerce_orders": frame}


def answer(question: str):
    plan = template_plan(question, {"ecommerce_orders": profile})
    result = execute_plan(plan, frames, settings)
    aggregation = aggregation_for_sql(plan.sql)
    return result, compute_findings(result.rows, aggregation)


# COMMAND ----------

for question in ["Total revenue by category", "Average revenue by region",
                 "Monthly revenue trend"]:
    result, facts = answer(question)
    print(question, "| chart:", choose_axes(result.rows)[2])
    for line in facts + caveats(result.rows, profile, result.truncated):
        print("  -", line)

# COMMAND ----------

_, total_facts = answer("Total revenue by category")
assert any("Home is highest" in f and "%" in f for f in total_facts)
_, average_facts = answer("Average revenue by region")
assert not any("%" in f or "total" in f for f in average_facts)
assert aggregation_for_sql("SELECT SUM(a) / COUNT(*) FROM t") == "rate"
print("Findings checks passed")
