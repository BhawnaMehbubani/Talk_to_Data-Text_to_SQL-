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

import pandas as pd

from app.ingest.loader import parse_number, parse_values

# COMMAND ----------

for value in ["$1,200.50", "₹99", "12%", "1,5", "nan", "abc"]:
    print(f"{value!r:12} -> {parse_number(value)}")

assert parse_number("$1,200.50") == 1200.50
assert parse_number("12%") == 0.12
assert parse_number("1,5") is None  # ambiguous, so not guessed

# COMMAND ----------

frame = pd.DataFrame({
    "amount": ["10", "20", "30", "40", "oops"],    # 80% numbers: converted
    "rating": ["1", "2", "3", "good", "bad"],      # 60% numbers: stays text
    "customer_id": ["001", "002", "003", "004", "005"],
}, dtype=object)
result = parse_values(frame)
print(result.frame)
print(result.frame.dtypes)
assert result.type_errors == {"amount": [4]}
assert result.frame["rating"].tolist()[3] == "good"
assert result.frame["customer_id"][0] == "001"
print("Number checks passed")
