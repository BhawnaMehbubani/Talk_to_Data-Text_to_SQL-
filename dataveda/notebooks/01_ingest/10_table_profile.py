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

for key in ["rows", "source_rows", "columns", "completeness", "duplicates", "issues"]:
    print(f"{key:14} {profile[key]}")
for column in profile["schema"]:
    print(column["name"], column["type"], column["missing"], column["unit"])

# COMMAND ----------

assert (profile["rows"], profile["source_rows"], profile["duplicates"]) == (200, 202, 2)
assert profile["issues"]["invalid_dates"] == 1
assert profile["issues"]["future_dates"] == 1
assert profile["issues"]["missing_values"] == 1
print("Profile checks passed")
