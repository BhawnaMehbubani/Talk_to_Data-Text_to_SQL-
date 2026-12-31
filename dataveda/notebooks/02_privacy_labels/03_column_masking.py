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

from app.core.config import get_settings
from app.guardrails.pii import MASK, mask_columns
from app.ingest.loader import (
    deduplicate, expand, is_date_column, parse_values, read_csv, screen_cells,
)

settings = get_settings()

# COMMAND ----------

content = (ROOT / "fixtures" / "saas_subscriptions.csv").read_bytes()
table = read_csv(content, "saas_subscriptions.csv", settings)["saas_subscriptions"]
unique = deduplicate(screen_cells(table.frame, settings))
typed = parse_values(unique.frame)
dates = {name for name in typed.frame.columns if is_date_column(name)}

protected, masked = mask_columns(typed.frame, dates)
before = expand(protected, unique.codes)  # Before is built from masked rows
print("masked columns:", masked)
print(protected.head())

# COMMAND ----------

assert masked == {"email"}
assert set(protected["email"].dropna()) == {MASK}
assert set(before["email"].dropna()) == {MASK}
assert typed.frame["email"].iloc[0].endswith("@example.com")  # input unchanged
print("Column masking checks passed")
