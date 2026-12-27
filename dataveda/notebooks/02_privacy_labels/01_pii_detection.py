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

from app.guardrails.pii import engine_mode, redact, scan

# COMMAND ----------

print("engine:", engine_mode())
samples = {
    "EMAIL_ADDRESS": "Write to asha@example.com today",
    "PHONE_NUMBER": "Call 555-0101 after lunch",
    "US_SSN": "Number on file 123-45-6789",
    "CREDIT_CARD": "Paid with 4111 1111 1111 1111",
}
for kind, text in samples.items():
    print(f"{kind:14} {scan(text)}  ->  {redact(text)}")
    assert kind in scan(text), kind

# COMMAND ----------

assert not scan("Total revenue by region")
assert "asha@example.com" not in redact(samples["EMAIL_ADDRESS"])
print("PII detection checks passed")
