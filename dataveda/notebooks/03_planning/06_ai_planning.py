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

from app.engine.planner import plan_with_model


@traceable(run_type="chain", name="plan_question")
def plan_question(question: str, schema: dict) -> dict:
    """Refusals are returned, not raised, so no data lands in a trace error."""
    try:
        plan = plan_with_model(question, schema, call, settings)
    except ValueError as error:
        return {"status": "unsupported", "message": str(error)}
    return {"status": "success", "kind": plan.kind, "sql": plan.sql,
            "parameters": plan.parameters}


# COMMAND ----------

with traced(tracer, PROJECT):
    planned = plan_question(
        question=redact("Total revenue for Europe only, by category"), schema=context)
    refused = plan_question(question="What is the capital of France?", schema=context)
tracer.flush()
print(planned["sql"], planned["parameters"])
print(refused["status"], "-", refused["message"])
for entry in gateway.calls:
    print(entry)

# COMMAND ----------

assert planned["kind"] == "sql"
assert "europe" in (planned["sql"] + str(planned["parameters"])).lower()
assert refused["status"] == "unsupported"
print("AI planning checks passed")
