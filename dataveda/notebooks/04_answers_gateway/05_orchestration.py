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

from app.core.config import get_settings
from app.ingest.loader import ingest

settings = get_settings()
content = (ROOT / "fixtures" / "ecommerce_orders.csv").read_bytes()
dataset = ingest(content, "ecommerce_orders.csv", settings)


from databricks_openai import DatabricksOpenAI

from app.guardrails.pii import redact
from app.llm.gateway import messages_for, parse_reply


def call(model: str, system: str, payload: dict) -> dict:
    """Direct call with gateway messages. Budget, cache and retries come next."""
    response = DatabricksOpenAI(timeout=settings.llm_timeout_s).chat.completions.create(
        model=model, messages=messages_for(system, payload),
        max_tokens=4000, temperature=settings.llm_temperature,
    )
    print(f"  [{model}: {response.usage.total_tokens} tokens]")
    return parse_reply(response.choices[0].message.content, redact)

# COMMAND ----------

import tempfile

from app.engine.service import ask
from app.finops.ledger import Ledger
from app.ingest.labels import LabelReview, review_labels
from app.llm.router import route

ledger = Ledger(Path(tempfile.mkdtemp()) / "finops.db")
model = route("label_review", settings)


def reviewer(payload: dict) -> LabelReview:
    system = "Merge only clear case or spelling variants, using the given ids."
    body = {**payload, "response_schema": LabelReview.model_json_schema()}
    return LabelReview.model_validate(call(model, system, body))


review_labels(dataset, reviewer, model)
print(dataset.health["ecommerce_orders"]["label_cleaning"]["changes"])

# COMMAND ----------


def run(question: str) -> dict:
    answer = ask(dataset, question, settings, call, redact, ledger, "demo")
    print(f"\n{question}\n  {answer['status']} | {answer.get('path', '-')}")
    print(" ", answer.get("narrative") or answer.get("message"))
    return answer


simple = run("Total revenue by region")
filtered = run("Total revenue for Europe by category")
blocked = run("Drop the orders table")
unrelated = run("What is the capital of France?")

# COMMAND ----------

assert simple["status"] == "success" and simple["path"] == "deterministic"
assert filtered["status"] == "success" and filtered["path"] == "ai"
assert blocked["status"] == "blocked"
assert unrelated["status"] == "unsupported"
assert ledger.avoided("demo") == 1 and len(ledger.recent_audit("demo")) == 1
print("Orchestration checks passed")
