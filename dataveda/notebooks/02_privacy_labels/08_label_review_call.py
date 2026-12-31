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

import pandas as pd

from app.finops.ledger import Ledger
from app.ingest.labels import LABEL_SYSTEM, LabelReview, review_column, skip_reason
from app.llm.gateway import Gateway
from app.llm.langchain_transport import langchain_transport
from app.llm.router import route

from app.core.config import get_settings
from app.guardrails.pii import redact
from app.llm.gateway import extract_text
from app.observability.tracing import traced, tracer_from_secret

settings = get_settings()
tracer = tracer_from_secret(dbutils, settings.langsmith_api_url, redact)
PROJECT = settings.langsmith_project

ledger = Ledger(Path(tempfile.mkdtemp()) / "finops.db")
gateway = Gateway(settings, ledger, langchain_transport(settings), redact)
call = gateway.bind("demo", "labels-demo")
model = route("label_review", settings)


def reviewer(payload: dict) -> LabelReview:
    """LangChain makes the call; the gateway keeps budget, cache and retries."""
    print("sent to model:", payload)
    body = {**payload, "response_schema": LabelReview.model_json_schema()}
    return LabelReview.model_validate(call(model, LABEL_SYSTEM, body))


# COMMAND ----------

region = pd.Series(
    ["North America"] * 6 + ["north america", "North Amercia", "Europe"], dtype=object)
assert skip_reason("region", region, set(), set()) is None  # screen before sending

with traced(tracer, PROJECT):
    cleaned, changes, unresolved = review_column(region, "demo", "region", reviewer)
tracer.flush()
print("changes:", changes)
print("unresolved:", unresolved)
print(cleaned.value_counts())
for entry in gateway.calls:
    print(entry)

# COMMAND ----------

assert len(cleaned) == len(region)
assert set(cleaned) <= set(region)  # the model can never invent a label
assert changes, f"No merge was accepted: {unresolved}"
print("Label review call passed")
