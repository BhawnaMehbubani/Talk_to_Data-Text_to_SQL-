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

from app.core.config import get_settings
from app.ingest.loader import ingest

settings = get_settings()
content = (ROOT / "fixtures" / "ecommerce_orders.csv").read_bytes()
dataset = ingest(content, "ecommerce_orders.csv", settings)

# COMMAND ----------

from app.engine.impact import quality_impact
from app.engine.planner import template_plan
from app.engine.service import execute_plan


def compare(question: str) -> dict:
    plan = template_plan(question, dataset.health)
    result = execute_plan(plan, dataset.tables, settings)
    impact = quality_impact(result, dataset.before_tables, settings)
    print(question, "|", impact["status"], "| changed:", impact.get("changed"))
    print("  before:", impact["before_findings"][1])
    print("  after: ", impact["after_findings"][1])
    return impact


# COMMAND ----------

impact = compare("Total revenue by category")
assert impact["status"] == "available" and impact["changed"]
before = sum(row["value"] for row in impact["before_rows"])
after = sum(row["value"] for row in impact["after_rows"])
assert before > after  # duplicates were counted before cleaning
print("Quality impact checks passed")
