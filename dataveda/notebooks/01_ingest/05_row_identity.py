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

import pandas as pd

from app.ingest.loader import deduplicate, expand

# COMMAND ----------

frame = pd.DataFrame({"item": ["pen", "book", "pen", "pen"], "qty": [1, 2, 1, 3]})
result = deduplicate(frame)
print(result.frame)
print("positions:", result.positions)
print("codes:", result.codes)
print("duplicate_of:", result.duplicate_of)

# COMMAND ----------

assert result.positions == [1, 2, 4]
assert result.codes == [0, 1, 0, 2]
assert result.duplicate_of == {3: 1}
assert expand(result.frame, result.codes).equals(frame)
print("Row identity checks passed")
