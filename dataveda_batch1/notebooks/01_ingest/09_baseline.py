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
from app.ingest.loader import deduplicate, expand, parse_values, read_csv, screen_cells

settings = get_settings()

# COMMAND ----------

content = (ROOT / "fixtures" / "ecommerce_orders.csv").read_bytes()
table = read_csv(content, "ecommerce_orders.csv", settings)["ecommerce_orders"]
unique = deduplicate(screen_cells(table.frame, settings))
typed = parse_values(unique.frame)
before = expand(typed.frame, unique.codes)

print("after rows:", len(typed.frame), "| before rows:", len(before))
print("invalid dates:", typed.invalid_dates)
print("future dates:", typed.future_dates)

# COMMAND ----------

after_total = typed.frame["revenue"].sum()
before_total = before["revenue"].sum()
duplicated = sum(typed.frame["revenue"].iloc[i] for i in (0, 6))
print(f"revenue before {before_total:.2f}, after {after_total:.2f}")

assert (len(before), len(typed.frame)) == (202, 200)
assert abs(before_total - after_total - duplicated) < 0.01
assert typed.invalid_dates == {"order_date": [4]}
assert typed.future_dates == {"order_date": [5]}
print("Baseline checks passed")
