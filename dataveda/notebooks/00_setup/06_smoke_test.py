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
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path.cwd().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from databricks_openai import DatabricksOpenAI

from app.core.config import get_settings
from app.finops.ledger import Ledger

settings = get_settings()
ledger = Ledger(Path(tempfile.mkdtemp()) / "finops.db")
session = uuid.uuid4().hex

# COMMAND ----------

# Setup check only: the real app will call models through the gateway.
client = DatabricksOpenAI(timeout=settings.llm_timeout_s)
started = time.perf_counter()
response = client.chat.completions.create(
    model=settings.llm_model_simple,
    messages=[{"role": "user", "content": "Reply with the word READY."}],
    max_tokens=settings.llm_max_output_tokens,
    temperature=settings.llm_temperature,
)
latency_ms = (time.perf_counter() - started) * 1000

content = response.choices[0].message.content
text = content if isinstance(content, str) else "".join(
    block.get("text", "") for block in content or [] if block.get("type") == "text"
)
assert "READY" in text.upper(), f"Unexpected reply: {text!r}"
assert response.usage, "The endpoint returned no token usage"

# COMMAND ----------

ledger.record_usage(
    session=session, task="smoke_test", model=settings.llm_model_simple,
    input_tokens=response.usage.prompt_tokens,
    output_tokens=response.usage.completion_tokens,
    latency_ms=latency_ms,
)
ledger.record_audit(session=session, rule="setup", action="allowed", text="smoke test")
assert len(ledger.recent_audit(session)) == 1
print(f"Smoke test passed in {latency_ms:.0f} ms")
