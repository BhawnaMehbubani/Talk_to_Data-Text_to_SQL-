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

frame, profile = load("saas_subscriptions")
context = schema_context({"saas_subscriptions": profile})
sent = json.dumps(context)
print(json.dumps(context, indent=2))

# COMMAND ----------

assert "@example.com" not in sent
assert not any(value in sent for value in frame["customer_id"])
assert not any(region in sent for region in frame["region"].dropna().unique())
for column in context["tables"][0]["columns"]:
    assert set(column) == {"name", "type", "stats", "masked", "unit", "date"}
    assert not (column["masked"] and column["stats"])
print("Disclosure boundary checks passed")
