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

from databricks_openai import DatabricksOpenAI

from app.engine.planner import plan_with_model
from app.llm.gateway import extract_json, extract_text


def call(model: str, system: str, payload: dict) -> dict:
    """Direct model call. The full gateway (budget, cache, retries) comes later."""
    response = DatabricksOpenAI(timeout=settings.llm_timeout_s).chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": json.dumps(payload)}],
        max_tokens=4000,  # reasoning tokens count too in this direct setup call
        temperature=settings.llm_temperature,
    )
    print(f"{model}: {response.usage.total_tokens} tokens")
    return extract_json(extract_text(response.choices[0].message.content))


# COMMAND ----------

_, profile = load("ecommerce_orders")
context = schema_context({"ecommerce_orders": profile})
question = redact("Total revenue for Europe only, by category")
plan = plan_with_model(question, context, call, settings)
print(plan.sql, plan.parameters)

# COMMAND ----------

assert plan.kind == "sql"
assert "europe" in (plan.sql + str(plan.parameters)).lower()

try:
    plan_with_model("What is the capital of France?", context, call, settings)
except ValueError as error:
    print("Refused:", error)
else:
    raise AssertionError("An unrelated question was planned")
print("AI planning checks passed")
