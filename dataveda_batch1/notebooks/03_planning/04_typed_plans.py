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

from pydantic import ValidationError

from app.engine.models import Plan

# COMMAND ----------

good = Plan(kind="sql", sql="SELECT 1", aggregation="raw")
print(good.model_dump())

# COMMAND ----------

bad_plans = {
    "missing sql": {"kind": "sql"},
    "arbitrary code": {"kind": "python", "code": "import os"},
    "unknown operation": {"kind": "python", "op": "delete_files",
                          "params": {"table": "t"}},
    "too many bins": {"kind": "python", "op": "distribution",
                      "params": {"table": "t", "bins": 1000}},
    "too many parameters": {"kind": "sql", "sql": "SELECT 1", "parameters": [1] * 21},
}
for name, data in bad_plans.items():
    try:
        Plan.model_validate(data)
    except ValidationError as error:
        print(f"{name}: rejected ({error.errors()[0]['type']})")
    else:
        raise AssertionError(f"{name} was accepted")
print("Typed plan checks passed")
