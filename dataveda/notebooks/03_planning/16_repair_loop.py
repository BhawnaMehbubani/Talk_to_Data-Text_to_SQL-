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

import tempfile

from langsmith import traceable

from app.finops.ledger import Ledger
from app.llm.gateway import Gateway
from app.llm.langchain_transport import langchain_transport
from app.observability.tracing import traced, tracer_from_secret

tracer = tracer_from_secret(dbutils, settings.langsmith_api_url, redact)
PROJECT = settings.langsmith_project
ledger = Ledger(Path(tempfile.mkdtemp()) / "finops.db")
gateway = Gateway(settings, ledger, langchain_transport(settings), redact)
call = gateway.bind("demo", "planning-demo")  # LangChain inside your gateway

frame, profile = load("ecommerce_orders")
frames = {"ecommerce_orders": frame}
context = schema_context({"ecommerce_orders": profile})

# COMMAND ----------

from app.engine.models import Plan
from app.engine.planner import PLANNER_SYSTEM
from app.engine.service import ExecutionFailed, execute_with_repair
from app.llm.router import route

# A deliberately wrong plan: there is no "profit" column.
broken = Plan(kind="sql", aggregation="sum",
              sql="SELECT region, SUM(profit) AS value FROM ecommerce_orders GROUP BY region")
fixed = broken.model_copy(update={"sql": broken.sql.replace("profit", "revenue")})

# COMMAND ----------

# Loop rules, tested with fake repair functions (no model).
result = execute_with_repair(broken, frames, settings, lambda plan, error: fixed, redact)
assert len(result.repairs) == 1 and len(result.rows) > 0

calls = []


def never_fixes(plan: Plan, error: str) -> Plan:
    calls.append(error)
    return broken


try:
    execute_with_repair(broken, frames, settings, never_fixes, redact)
except ExecutionFailed as failure:
    assert len(failure.repairs) == 3 and len(calls) == 2
    print("gave up after 3 attempts")
else:
    raise AssertionError("The loop did not stop")

empty = Plan(kind="sql", sql="SELECT region FROM ecommerce_orders WHERE region = 'Mars'")
calls.clear()
assert execute_with_repair(empty, frames, settings, never_fixes, redact).rows.empty
assert not calls
print("empty result kept as a valid answer")

# COMMAND ----------


def model_repair(plan: Plan, error: str) -> Plan:
    payload = {"question": "Total revenue by region", "schema": context,
               "prior_plan": plan.model_dump(), "error": error,
               "response_schema": Plan.model_json_schema()}
    return Plan.model_validate(call(route("repair", settings), PLANNER_SYSTEM, payload))


@traceable(run_type="chain", name="repair_plan")
def repair_demo(question: str, sql: str) -> dict:
    result = execute_with_repair(broken, frames, settings, model_repair, redact)
    print(result.rows.to_string(index=False))  # shown here, never sent to LangSmith
    return {"status": "success", "sql": result.plan.sql,
            "repair_count": len(result.repairs), "row_count": len(result.rows)}


with traced(tracer, PROJECT):
    outcome = repair_demo(question="Total revenue by region", sql=broken.sql)
tracer.flush()
print(outcome)
assert outcome["repair_count"] >= 1
print("Repair loop checks passed")
