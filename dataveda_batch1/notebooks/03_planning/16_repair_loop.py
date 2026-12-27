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

from app.engine.models import Plan
from app.engine.planner import PLANNER_SYSTEM
from app.engine.service import ExecutionFailed, execute_with_repair
from app.llm.gateway import extract_json, extract_text
from app.llm.router import route

frame, profile = load("ecommerce_orders")
frames = {"ecommerce_orders": frame}
context = schema_context({"ecommerce_orders": profile})

# A deliberately wrong plan: there is no "profit" column.
broken = Plan(kind="sql", aggregation="sum",
              sql="SELECT region, SUM(profit) AS value FROM ecommerce_orders GROUP BY region")
fixed = broken.model_copy(update={"sql": broken.sql.replace("profit", "revenue")})

# COMMAND ----------

result = execute_with_repair(broken, frames, settings, lambda plan, error: fixed, redact)
print("repairs:", len(result.repairs), "|", result.repairs[0]["error"])
assert len(result.repairs) == 1 and len(result.rows) > 0

calls = []


def never_fixes(plan: Plan, error: str) -> Plan:
    calls.append(error)
    return broken


try:
    execute_with_repair(broken, frames, settings, never_fixes, redact)
except ExecutionFailed as failure:
    print("gave up after", len(failure.repairs), "attempts")
    assert len(failure.repairs) == 3 and len(calls) == 2
else:
    raise AssertionError("The loop did not stop")

empty = Plan(kind="sql", sql="SELECT region FROM ecommerce_orders WHERE region = 'Mars'")
calls.clear()
result = execute_with_repair(empty, frames, settings, never_fixes, redact)
assert result.rows.empty and not calls
print("empty result kept as a valid answer")

# COMMAND ----------

QUESTION = "Total revenue by region"


def model_repair(plan: Plan, error: str) -> Plan:
    """Ask the large model for a replacement plan."""
    model = route("repair", settings)
    payload = {"question": QUESTION, "schema": context, "prior_plan": plan.model_dump(),
               "error": error, "response_schema": Plan.model_json_schema()}
    response = DatabricksOpenAI(timeout=settings.llm_timeout_s).chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": PLANNER_SYSTEM},
                  {"role": "user", "content": json.dumps(payload)}],
        max_tokens=4000,
        temperature=settings.llm_temperature,
    )
    print(f"{model}: {response.usage.total_tokens} tokens")
    return Plan.model_validate(
        extract_json(extract_text(response.choices[0].message.content))
    )


result = execute_with_repair(broken, frames, settings, model_repair, redact)
print(result.plan.sql or result.plan.op)
print(result.rows.to_string(index=False))
assert result.repairs
print("Repair loop checks passed")
