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

import time
import uuid

from databricks.sdk import WorkspaceClient
from langsmith import traceable, tracing_context

from app.guardrails.pii import redact
from app.observability.tracing import build_client

# Your account is on the AWS region. removeAll() clears the old box value.
dbutils.widgets.removeAll()
dbutils.widgets.text("api_url", "https://aws.api.smith.langchain.com")
API_URL = dbutils.widgets.get("api_url")
PROJECT = "dataveda"

# COMMAND ----------

# Stores the key once as a Databricks secret. It is never written in the notebook.
from getpass import getpass

workspace = WorkspaceClient()
if "dataveda" not in [scope.name for scope in workspace.secrets.list_scopes()]:
    workspace.secrets.create_scope("dataveda")
if "langsmith_api_key" not in [s.key for s in workspace.secrets.list_secrets("dataveda")]:
    workspace.secrets.put_secret(
        "dataveda", "langsmith_api_key", string_value=getpass("LangSmith API key: "))

client = build_client(
    dbutils.secrets.get("dataveda", "langsmith_api_key"), API_URL, redact)

# COMMAND ----------


@traceable(run_type="chain", name="connection_test")
def connection_test(question: str, secret_note: str) -> dict:
    return {"status": "success", "row_count": 1, "rows": [{"value": 987654}]}


marker = uuid.uuid4().hex[:8]
with tracing_context(enabled=True, client=client, project_name=PROJECT):
    connection_test(question=f"connection {marker}", secret_note="do not send")
client.flush()
time.sleep(10)

# COMMAND ----------

# A new trace can take a little while to appear, so try a few times.
for attempt in range(6):
    runs = list(client.list_runs(project_name=PROJECT, is_root=True, limit=5))
    run = next((r for r in runs if marker in str(r.inputs)), None)
    if run is not None and run.outputs:
        break
    time.sleep(5)
assert run is not None, "The trace did not arrive. Check the error above."
print("inputs: ", run.inputs)
print("outputs:", run.outputs)
assert "secret_note" not in run.inputs
assert "rows" not in run.outputs and "987654" not in str(run.outputs)
print("LangSmith connection checks passed")
