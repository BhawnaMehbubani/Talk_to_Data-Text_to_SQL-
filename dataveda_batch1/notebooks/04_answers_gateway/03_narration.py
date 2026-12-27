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

from databricks_openai import DatabricksOpenAI

from app.engine.findings import narrate
from app.llm.gateway import extract_json, extract_text
from app.llm.router import route


def call(model: str, system: str, payload: dict) -> dict:
    response = DatabricksOpenAI(timeout=settings.llm_timeout_s).chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": json.dumps(payload)}],
        max_tokens=2000,
        temperature=settings.llm_temperature,
    )
    return extract_json(extract_text(response.choices[0].message.content))


_, facts = answer("Total revenue by category")
text, source = narrate(facts, call, route("narration", settings))
print(source, "->", text)

# COMMAND ----------


def invents(model, system, payload):
    return {"narrative": "Revenue will reach 999,999 next year."}


def fails(model, system, payload):
    raise TimeoutError


for fake in (invents, fails):
    assert narrate(facts, fake, "any") == (" ".join(facts), "computed")
print("Narration checks passed")
