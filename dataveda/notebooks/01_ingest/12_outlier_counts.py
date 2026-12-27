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

import re

from app.core.config import get_settings
from app.ingest.loader import deduplicate, parse_values, read_csv, screen_cells
from app.profile.service import profile_table

settings = get_settings()


def redact_email(text: str) -> str:
    """Temporary stand-in until the PII engine is built in 02_privacy_labels."""
    return re.sub(r"[\w.+-]+@[\w.-]+", "[EMAIL]", text)


content = (ROOT / "fixtures" / "ecommerce_orders.csv").read_bytes()
table = read_csv(content, "ecommerce_orders.csv", settings)["ecommerce_orders"]
unique = deduplicate(screen_cells(table.frame, settings))
typed = parse_values(unique.frame)
profile = profile_table(unique, typed, table.original_columns, table.primary_key,
                        masked=set(), redact=redact_email)

# COMMAND ----------

import pandas as pd

from app.profile.service import outlier_rows

found = outlier_rows(typed.frame["revenue"])
print("revenue outliers:", profile["outliers"]["revenue"])
for index in found["iqr"]:
    print("original row", unique.positions[index], typed.frame["revenue"].iloc[index])

# COMMAND ----------

assert [unique.positions[i] for i in found["iqr"]] == [11]
assert [unique.positions[i] for i in found["zscore"]] == [11]
assert outlier_rows(pd.Series([5.0, 5.0, 5.0])) == {"iqr": [], "zscore": []}
assert len(typed.frame) == 200  # outliers are flagged, never deleted
print("Outlier checks passed")
