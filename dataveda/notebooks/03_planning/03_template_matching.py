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

profiles = {"ecommerce_orders": load("ecommerce_orders")[1]}


def show(question: str, **options):
    plan = template_plan(question, profiles, **options)
    print(f"{question!r}\n   -> {plan.sql or plan.op or plan.kind if plan else 'MODEL'}")
    return plan


# COMMAND ----------

assert show("Total revenue by category").aggregation == "sum"
assert show("Average revenue by region").aggregation == "avg"
assert show("Monthly revenue trend").chart == "line"
assert show("Find revenue outliers").op == "outliers_iqr"
assert show("How many rows?").kind == "metadata"
for question in ["Total revenue excluding Europe", "Total revenue in 2025",
                 "Total revenue by colour", "Why did sales fall?"]:
    assert show(question) is None, question

# COMMAND ----------

# Strict matching is now the default: unfamiliar words go to the model.
for question in ["Total revenue in Europe", "Total profit by region"]:
    assert show(question) is None, question
    assert show(question, strict=False) is not None  # the old, unsafe behaviour
print("Template checks passed")
