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
from app.llm.router import complexity, route

settings = get_settings()
tables = ["orders", "customers"]

# COMMAND ----------

for question in ["Total revenue by region",
                 "Compare churn by region",
                 "Join orders with customers"]:
    model = route("planning", settings, question, tables)
    print(f"{complexity(question, tables)}  {model:28} {question}")

# COMMAND ----------

assert route("planning", settings, "Total revenue", tables) == settings.llm_model_simple
assert route("planning", settings, "Join orders with customers", tables) == (
    settings.llm_model_complex
)
assert route("repair", settings) == settings.llm_model_complex
assert route("narration", settings) == settings.llm_model_simple
print("Router checks passed")
