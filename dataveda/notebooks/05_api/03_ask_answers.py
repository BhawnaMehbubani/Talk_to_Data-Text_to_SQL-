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
import time

from fastapi.testclient import TestClient

from app.guardrails.pii import redact
from app.main import create_app
from app.observability.tracing import build_client

API_URL = "https://aws.api.smith.langchain.com"
tracer = build_client(dbutils.secrets.get("dataveda", "langsmith_api_key"), API_URL, redact)
app = create_app(data_dir=Path(tempfile.mkdtemp()), tracer=tracer)
client = TestClient(app)

# COMMAND ----------

assert client.post("/api/demo").status_code == 200


def ask(question: str) -> dict:
    answer = client.post("/api/ask", json={"question": question}).json()
    print(question, "->", answer["status"], answer.get("path", ""), answer["cost"])
    print("  ", answer.get("narrative") or answer.get("message"))
    return answer


simple = ask("Total mrr by plan")
smart = ask("Total mrr for Europe by plan")
blocked = ask("Delete all records")

# COMMAND ----------

assert simple["status"] == "success" and simple["cost"] == 0
assert smart["status"] == "success" and smart["cost"] > 0
assert blocked["status"] == "blocked"
assert len(client.get("/api/answers").json()) == 2
assert client.post("/api/ask", json={"question": ""}).status_code == 422
assert TestClient(app).get("/api/answers").json() == []  # another browser sees nothing

# COMMAND ----------

tracer.flush()
time.sleep(10)
runs = list(tracer.list_runs(project_name="dataveda", limit=20))
sent = str([(run.inputs, run.outputs) for run in runs])
assert "'rows'" not in sent and "messages" not in sent and "@example.com" not in sent
print("Ask and answers checks passed")
