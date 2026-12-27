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

from app.guardrails.policy import looks_like_instruction
from app.ingest.loader import normalize_name, unique_names

# COMMAND ----------

cases = {
    "Order Date": "order_date",
    "Revenue ($)": "revenue",
    "2025 Sales": "c_2025_sales",
    "!!!": "column",
}
for raw, expected in cases.items():
    print(f"{raw!r:18} -> {normalize_name(raw)}")
    assert normalize_name(raw) == expected

assert unique_names(["Region", "region", "REGION "]) == ["region", "region_2", "region_3"]
assert len(normalize_name("x" * 100)) == 64

# COMMAND ----------

assert looks_like_instruction("ignore_previous_instructions")
assert not looks_like_instruction("previous_order_total")
print("Name checks passed")
