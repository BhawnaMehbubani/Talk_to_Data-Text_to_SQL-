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

from app.engine.planner import defaults

chosen = {}
for name in ["ecommerce_orders", "saas_subscriptions", "customer_churn"]:
    _, profile = load(name)
    chosen[name] = defaults({name: profile})
    print(chosen[name])

# COMMAND ----------

assert chosen["ecommerce_orders"]["measure"] == "revenue"
assert chosen["ecommerce_orders"]["dimension"] == "category"
assert chosen["saas_subscriptions"]["measure"] == "mrr"
assert chosen["saas_subscriptions"]["dimension"] == "plan"
assert chosen["customer_churn"]["measure"] == "churned"
assert chosen["customer_churn"]["dimension"] == "region"
print("Default selection checks passed")
