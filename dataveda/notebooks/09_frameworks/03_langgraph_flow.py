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

import tempfile

from langsmith import tracing_context

from app.core.config import get_settings
from app.engine.graph import ask_graph, build_graph
from app.engine.service import ask
from app.finops.ledger import Ledger
from app.guardrails.pii import redact
from app.ingest.loader import ingest
from app.llm.gateway import Gateway
from app.llm.langchain_transport import langchain_transport
from app.observability.tracing import build_client

dbutils.widgets.removeAll()
dbutils.widgets.dropdown("trace", "yes", ["no", "yes"])
tracing = dbutils.widgets.get("trace") == "yes"
client = build_client(
    dbutils.secrets.get("dataveda", "langsmith_api_key"),
    "https://aws.api.smith.langchain.com", redact) if tracing else None

settings = get_settings()
ledger = Ledger(Path(tempfile.mkdtemp()) / "finops.db")
content = (ROOT / "fixtures" / "ecommerce_orders.csv").read_bytes()
dataset = ingest(content, "ecommerce_orders.csv", settings)
gateway = Gateway(settings, ledger, langchain_transport(settings), redact)
call = gateway.bind("demo", dataset.fingerprint)

# COMMAND ----------

graph = build_graph(dataset, settings, call, redact, ledger, "demo")
print(graph.get_graph().draw_mermaid())

# COMMAND ----------


def run(question: str, model_call=call, flow=ask_graph) -> dict:
    with tracing_context(enabled=tracing, client=client, project_name="dataveda"):
        answer = flow(dataset, question, settings, model_call, redact, ledger, "demo")
    print(f"{question}\n  {answer['status']} {answer.get('path', '')}")
    print(" ", answer.get("narrative") or answer.get("message"))
    return answer


simple = run("Total revenue by region")
smart = run("Total revenue for Europe by category")
blocked = run("Drop the orders table")
assert simple["path"] == "deterministic" and smart["path"] == "ai"
assert blocked["status"] == "blocked"
assert run("Total revenue by region", flow=ask)["rows"] == simple["rows"]  # same result

# COMMAND ----------

BROKEN = {"kind": "sql", "sql": "SELECT SUM(profit) AS value FROM ecommerce_orders"}
FIXED = {"kind": "sql", "sql": "SELECT SUM(revenue) AS value FROM ecommerce_orders"}


def scripted(always_broken: bool):
    def fake(model, system, payload):
        if "prior_plan" in payload:
            return BROKEN if always_broken else FIXED
        if "response_schema" in payload:
            return BROKEN
        if "facts" in payload:
            return {"narrative": "Returned rows: 1."}
        return {"relevant": True}
    return fake


repaired = run("Earnings overall please", scripted(False))
assert repaired["status"] == "success" and len(repaired["repairs"]) == 1
failed = run("Earnings overall please", scripted(True))
assert failed["status"] == "unsupported" and len(failed["repairs"]) == 3
if client:
    client.flush()
print("LangGraph flow checks passed")
