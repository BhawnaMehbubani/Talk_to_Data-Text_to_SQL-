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

import pandas as pd

from app.ingest.labels import skip_reason

# COMMAND ----------

columns = {
    "region": ["Europe", "europe"],
    "email": ["a@example.com", "b@example.com"],
    "product_code": ["AB", "CD"],
    "signup_date": ["2025-01-01", "2025-01-02"],
    "status": ["Active", "Active"],
    "notes": ["short", "x" * 121],
    "contact": ["call 555-0101", "none"],
}
reasons = {}
for name, values in columns.items():
    series = pd.Series(values, dtype=object)
    reasons[name] = skip_reason(name, series, {"signup_date"}, {"email"})
    print(f"{name:14} {reasons[name] or 'ELIGIBLE'}")

# COMMAND ----------

assert reasons["region"] is None
assert reasons["contact"] == "redaction changed a label"
assert all(reason for name, reason in reasons.items() if name != "region")
print("Eligibility checks passed")
