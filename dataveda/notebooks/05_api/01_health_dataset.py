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

from fastapi.testclient import TestClient

from app.main import create_app

app = create_app(data_dir=Path(tempfile.mkdtemp()))  # temporary ledger and audit log
client = TestClient(app)

# COMMAND ----------

response = client.get("/api/health")
print(response.status_code, response.json())
print(response.headers["content-security-policy"])
print(response.headers["set-cookie"])

# COMMAND ----------

assert response.status_code == 200
assert "HttpOnly" in response.headers["set-cookie"]
assert response.headers["cache-control"] == "no-store"
assert client.get("/api/dataset").status_code == 400
evil = client.post("/api/demo", headers={"Origin": "http://evil.example"})
assert evil.status_code == 403
print("Health and dataset checks passed")
