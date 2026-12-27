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

from datetime import date

import pandas as pd

from app.ingest.loader import parse_date, parse_values

# COMMAND ----------

for value in ["2025-03-04", "03/04/2025", "March 4, 2025", "13/13/2025", "March", "not-a-date"]:
    print(f"{value!r:18} -> {parse_date(value)}")

assert parse_date("03/04/2025") == "2025-03-04"  # month first
assert parse_date("March") is None

# COMMAND ----------

frame = pd.DataFrame({"order_date": ["2025-01-05", "bad", "2099-01-01", None]}, dtype=object)
result = parse_values(frame, today=date(2026, 1, 1))  # fixed date, repeatable test
print(result.frame)
assert result.invalid_dates == {"order_date": [1]}
assert result.future_dates == {"order_date": [2]}
print("Date checks passed")
