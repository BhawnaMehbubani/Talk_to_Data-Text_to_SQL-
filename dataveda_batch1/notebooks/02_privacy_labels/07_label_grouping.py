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

from app.ingest.labels import group_labels

# COMMAND ----------

labels = ["North America", "north america", "North Amercia", "Europe", "europe", "Asia Pacific"]
groups = group_labels(labels)
for group in groups:
    print(group)

# COMMAND ----------

assert groups == [["North America", "north america", "North Amercia"], ["Europe", "europe"]]
assert group_labels(["Books", "Games"]) == []
print("Grouping checks passed")
