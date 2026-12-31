# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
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
import time
import uuid

from databricks_langchain import ChatDatabricks
from langchain_core.messages import HumanMessage
from langsmith import traceable

from app.finops.ledger import Ledger

from app.core.config import get_settings
from app.guardrails.pii import redact
from app.llm.gateway import extract_text
from app.observability.tracing import traced, tracer_from_secret

settings = get_settings()
tracer = tracer_from_secret(dbutils, settings.langsmith_api_url, redact)
PROJECT = settings.langsmith_project

ledger = Ledger(Path(tempfile.mkdtemp()) / "finops.db")
session = uuid.uuid4().hex

# COMMAND ----------


@traceable(run_type="chain", name="smoke_test")
def smoke_test(question: str) -> dict:
    """Setup check only: the app itself calls models through the gateway."""
    llm = ChatDatabricks(
        endpoint=settings.llm_model_simple, temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_output_tokens, timeout=settings.llm_timeout_s)
    reply = llm.invoke([HumanMessage(content=question)])
    assert "READY" in extract_text(reply.content).upper(), "Unexpected reply"
    usage = reply.usage_metadata
    return {"status": "success", "input_tokens": usage["input_tokens"],
            "output_tokens": usage["output_tokens"]}


started = time.perf_counter()
with traced(tracer, PROJECT):
    result = smoke_test("Reply with the word READY.")
latency_ms = (time.perf_counter() - started) * 1000
tracer.flush()

# COMMAND ----------

ledger.record_usage(
    session=session, task="smoke_test", model=settings.llm_model_simple,
    input_tokens=result["input_tokens"], output_tokens=result["output_tokens"],
    latency_ms=latency_ms)
ledger.record_audit(session=session, rule="setup", action="allowed", text="smoke test")
assert len(ledger.recent_audit(session)) == 1
print(f"Smoke test passed in {latency_ms:.0f} ms")
