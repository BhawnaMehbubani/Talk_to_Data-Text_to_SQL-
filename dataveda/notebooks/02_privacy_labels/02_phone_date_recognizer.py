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

import re

from app.guardrails.pii import PHONE_REGEX, blank_iso_dates, scan

# COMMAND ----------

text = "Joined 2099-01-01, phone 555-0101"
print(blank_iso_dates(text))
assert len(blank_iso_dates(text)) == len(text)

print("before:", re.findall(PHONE_REGEX, text))
print("after: ", re.findall(PHONE_REGEX, blank_iso_dates(text)))
assert re.findall(PHONE_REGEX, blank_iso_dates(text)) == ["555-0101"]

# COMMAND ----------

assert "PHONE_NUMBER" not in scan("2099-01-01")
assert "PHONE_NUMBER" in scan(text)
print("Phone and date checks passed")
