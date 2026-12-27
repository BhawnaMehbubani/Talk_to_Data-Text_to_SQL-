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
from app.ingest.loader import decode_csv, read_csv, sniff_delimiter

settings = get_settings()

# COMMAND ----------

# The same accented word in three encodings must decode identically.
for encoding in ["utf-8-sig", "utf-16", "cp1252"]:
    assert decode_csv("city\ncafé".encode(encoding)) == "city\ncafé", encoding
assert sniff_delimiter("a;b;c\n1;2;3\n") == ";"

# COMMAND ----------

content = (ROOT / "fixtures" / "saas_subscriptions.csv").read_bytes()
table = read_csv(content, "saas_subscriptions.csv", settings)["saas_subscriptions"]
assert len(table.frame) == 202
print(table.frame.head())

# COMMAND ----------

try:
    read_csv(b"", "empty.csv", settings)
except ValueError as error:
    print("Rejected as expected:", error)
else:
    raise AssertionError("An empty file was accepted")
