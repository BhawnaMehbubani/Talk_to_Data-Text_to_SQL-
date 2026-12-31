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

from app.ingest.labels import LabelReview, review_column, validate_merges

GROUP = ["North America", "north america", "North Amercia"]

# COMMAND ----------


def review(labels, canonical=0, confidence="high") -> LabelReview:
    return LabelReview(merges=[
        {"labels": labels, "canonical": canonical, "confidence": confidence}
    ])


assert validate_merges(review([0, 1, 2]), GROUP) == {
    "north america": "North America", "North Amercia": "North America",
}
rejected = {
    "uncertain": review([0, 1], confidence="uncertain"),
    "unknown id": review([0, 9]),
    "repeated id": review([0, 0]),
    "canonical outside": review([0, 1], canonical=2),
}
for name, bad in rejected.items():
    assert validate_merges(bad, GROUP) == {}, name
    print(f"{name}: rejected")
assert validate_merges(review([0, 1]), ["Europe", "Latin America"]) == {}

# COMMAND ----------


def broken(payload):
    raise TimeoutError


series = pd.Series(GROUP, dtype=object)
cleaned, changes, unresolved = review_column(series, "demo", "region", broken)
assert cleaned.equals(series) and not changes
print(unresolved)
print("Merge validation checks passed")
