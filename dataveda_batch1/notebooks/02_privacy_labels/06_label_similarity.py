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

from app.ingest.labels import similar, similar_pairs

# COMMAND ----------

labels = ["North America", "north america", "North Amercia", "Latin America", "Europe"]
pairs = similar_pairs(labels)
for pair in pairs:
    print(pair)

# COMMAND ----------

assert len(pairs) == 3
assert not similar("Latin America", "North America")
assert not similar("Male", "Male ".replace("a", "u"))  # short labels need equality
assert similar("  EUROPE ", "europe")
print("Similarity checks passed")
