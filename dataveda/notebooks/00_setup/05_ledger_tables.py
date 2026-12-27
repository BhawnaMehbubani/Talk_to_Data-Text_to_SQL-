# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
import sys
import tempfile
from pathlib import Path

ROOT = Path.cwd().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.finops.ledger import Ledger

# COMMAND ----------

# A fresh temporary database, so reruns start clean.
ledger = Ledger(Path(tempfile.mkdtemp()) / "finops.db")

ledger.record_usage(session="demo", task="plan", model="test-model",
                    input_tokens=100, output_tokens=20, actual=0.002)
ledger.record_usage(session="demo", task="repair", model="test-model",
                    input_tokens=150, output_tokens=30, actual=0.003)
ledger.record_audit(session="demo", rule="read_only", action="blocked", text="x" * 500)
ledger.record_avoided("demo")
ledger.record_avoided("demo")

# COMMAND ----------

assert abs(ledger.spent("demo") - 0.005) < 1e-9
assert ledger.spent("someone-else") == 0
assert ledger.avoided("demo") == 2
assert len(ledger.recent_audit("demo")[0][3]) == 300
print("Ledger checks passed")
