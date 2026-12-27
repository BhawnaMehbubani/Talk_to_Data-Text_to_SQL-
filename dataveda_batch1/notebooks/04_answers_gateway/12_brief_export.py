# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %pip install -r ../../requirements.txt

# COMMAND ----------

# MAGIC %restart_python

# COMMAND ----------

import sys
from pathlib import Path

ROOT = Path.cwd().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import tempfile

from app.core.config import get_settings
from app.engine.service import ask
from app.export.brief import ReviewError, make_brief
from app.finops.ledger import Ledger
from app.guardrails.pii import redact
from app.ingest.loader import ingest

settings = get_settings()
ledger = Ledger(Path(tempfile.mkdtemp()) / "finops.db")
content = (ROOT / "fixtures" / "ecommerce_orders.csv").read_bytes()
dataset = ingest(content, "ecommerce_orders.csv", settings)


def no_model(*args):
    raise AssertionError("These questions must not need a model")


# COMMAND ----------

answers = [ask(dataset, q, settings, no_model, redact, ledger, "s1")
           for q in ["Total revenue by category", "Total revenue by region"]]
review = dict(reviewer="Test Reviewer", sql_reviewed=True, caveats_read=True,
              redactor=redact)
markdown = make_brief(dataset, answers, output="markdown", **review)
pdf = make_brief(dataset, answers, output="pdf", **review)
print(markdown.decode()[:1500])

# COMMAND ----------

out = Path(tempfile.mkdtemp()) / "brief.pdf"
out.write_bytes(pdf)
assert pdf.startswith(b"%PDF") and b"## Attribution" in markdown

try:
    make_brief(dataset, answers, output="pdf", **{**review, "caveats_read": False})
except ReviewError as error:
    print("Blocked:", error)
else:
    raise AssertionError("Export without review")
print("Brief export checks passed")
