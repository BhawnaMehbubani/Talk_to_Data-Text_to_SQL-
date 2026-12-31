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

response = client.post("/api/demo")
body = response.json()
print(response.status_code, body["name"], body["rows"], body["source_rows"])
print(body["suggestions"])
print(body["preview"]["saas_subscriptions"][0])

# COMMAND ----------

assert response.status_code == 200
assert body["preview"]["saas_subscriptions"][0]["email"] == "[MASKED]"
assert len(body["preview"]["saas_subscriptions"]) == 8

bad = client.post("/api/upload", files={"file": ("x.exe", b"abc")})
assert bad.status_code == 400
assert client.get("/api/dataset").json()["name"] == body["name"]  # old data kept

good = client.post("/api/upload", files={"file": ("tiny.csv", b"city,sales\nPune,10\n")})
assert good.status_code == 200 and good.json()["rows"] == 1
print("Demo and upload checks passed")
