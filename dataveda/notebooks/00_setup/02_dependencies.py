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

from importlib.metadata import version

PACKAGES = [
    "fastapi", "pydantic", "pydantic-settings", "pandas", "numpy", "scipy",
    "sqlglot", "openai", "databricks-openai", "presidio-analyzer", "reportlab",
]

for name in PACKAGES:
    print(f"{name:20} {version(name)}")
