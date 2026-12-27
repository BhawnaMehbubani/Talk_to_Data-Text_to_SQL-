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

from app.core.config import get_settings
from app.finops.ledger import Ledger

settings = get_settings()
ledger = Ledger(Path(tempfile.mkdtemp()) / "finops.db")

# COMMAND ----------

for model, estimate, actual in [("small", 0.01, 0.002), ("small", 0.01, 0.004),
                                ("large", 0.02, 0.010)]:
    ledger.record_usage(session="s1", task="planning", model=model, input_tokens=100,
                        output_tokens=50, estimate=estimate, actual=actual)
ledger.record_avoided("s1")

report = ledger.summary("s1", budget=0.02, warn_pct=settings.finops_warn_at_pct, answers=4)
for key, value in report.items():
    print(f"{key:24} {value}")

# COMMAND ----------

assert abs(report["spent"] - 0.016) < 1e-12
assert report["warning"] and round(report["used_pct"]) == 80
assert report["models"]["small"]["calls"] == 2
assert abs(report["cost_per_answer"] - 0.004) < 1e-12
assert ledger.summary("new", 1.0, 80, 0)["cost_per_answer"] is None
print("Budget ledger checks passed")
