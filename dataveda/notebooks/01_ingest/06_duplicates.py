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
from app.ingest.loader import deduplicate, expand, read_csv, screen_cells

settings = get_settings()

# COMMAND ----------

content = (ROOT / "fixtures" / "saas_subscriptions.csv").read_bytes()
table = read_csv(content, "saas_subscriptions.csv", settings)["saas_subscriptions"]
screened = screen_cells(table.frame, settings)
result = deduplicate(screened)

print("source rows:", len(screened))
print("analysis rows:", len(result.frame))
print("duplicate -> retained:", result.duplicate_of)

# COMMAND ----------

assert len(result.frame) == 200
assert result.duplicate_of == {201: 1, 202: 7}
assert len(expand(result.frame, result.codes)) == 202
print("Duplicate checks passed")
