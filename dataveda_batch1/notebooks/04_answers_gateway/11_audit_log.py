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

from app.guardrails.audit_logger import AuditLogger

# COMMAND ----------

path = Path(tempfile.mkdtemp()) / "audit.jsonl"
log = AuditLogger(path)
log.write(trace_id="t1", verdict="ALLOW", generated_sql="SELECT 1")
log.write(trace_id="t2", verdict="BLOCK", generated_sql="DROP TABLE x")
log.write(trace_id="t3", verdict="ALLOW", generated_sql="SELECT 2")
assert log.verify() is None
print("chain intact")

# COMMAND ----------

original = path.read_text()
path.write_text(original.replace('"BLOCK"', '"ALLOW"'))  # someone edits history
print("edited, broken at line:", log.verify())
assert log.verify() == 2

lines = original.splitlines(keepends=True)
path.write_text(lines[0] + lines[2])  # someone deletes a record
assert log.verify() == 2

path.write_text("".join(lines[:2]))  # the known limit: the tail is removed
assert log.verify() is None
print("Audit log checks passed")
