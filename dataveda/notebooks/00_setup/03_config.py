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

# This notebook sits in <root>/notebooks/00_setup
ROOT = Path.cwd().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# COMMAND ----------

from app.core.config import get_settings

settings = get_settings()
for key, value in settings.model_dump().items():
    print(f"{key:30} {value}")

# COMMAND ----------

# Negative test: a bad value must be rejected at startup.
from pydantic import ValidationError

from app.core.config import Settings

try:
    Settings(finops_session_budget_usd=0.01)
except ValidationError as error:
    print("Rejected as expected:", error.errors()[0]["msg"])
else:
    raise AssertionError("Invalid budgets were accepted")
