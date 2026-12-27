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

from app.ingest.quality_details import MASK, QualityDetails

for issue, entry in profile["quality_details"].items():
    print(issue, entry["total"], entry["rows"][0])

# COMMAND ----------

details = QualityDetails()
for row in range(1, 61):
    details.add("demo", row, "email", f"user{row}@example.com")
result = details.finish(masked={"email"}, original_names={"email": "Email"}, redact=redact_email)

assert result["demo"]["total"] == 60          # every problem is counted
assert len(result["demo"]["rows"]) == 50      # only 50 examples are kept
assert result["demo"]["rows"][0]["value"] == MASK
print("Quality detail checks passed")
