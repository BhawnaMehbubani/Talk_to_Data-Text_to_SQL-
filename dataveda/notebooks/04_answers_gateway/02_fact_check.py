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

from app.engine.findings import fact_check

# COMMAND ----------

evidence = ["Europe is 11,391.23.", "Asia Pacific is 113,753.01."]
cases = {
    "correct": ("Europe reached 11391.23.", True),
    "invented number": ("Europe reached 12,000.", False),
    "causal claim": ("Europe is 11,391.23 because demand fell.", False),
    "swapped labels": ("Europe reached 113,753.01.", True),  # known limit
}
for name, (text, expected) in cases.items():
    result = fact_check(text, evidence)
    print(f"{name:16} accepted={result}")
    assert result is expected, name
print("Fact check checks passed")
