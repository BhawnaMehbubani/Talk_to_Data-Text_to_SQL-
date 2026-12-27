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

import sqlite3
import tempfile

from app.core.config import get_settings
from app.ingest.loader import read_sqlite

settings = get_settings()


def make_database(script: str) -> bytes:
    """Build a small SQLite file and return its bytes."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sample.db"
        db = sqlite3.connect(path)
        db.executescript(script)
        db.close()
        return path.read_bytes()


# COMMAND ----------

content = make_database("""
    CREATE TABLE "Sales Orders" (Region TEXT, "Order ID" INTEGER, PRIMARY KEY ("Order ID"));
    INSERT INTO "Sales Orders" VALUES ('Europe', 1), ('Asia Pacific', 2);
""")
table = read_sqlite(content, settings)["sales_orders"]
assert list(table.frame.columns) == ["region", "order_id"]
assert table.primary_key == ["order_id"]
print(table.frame)

# COMMAND ----------

bad_files = {
    "not a database": b"hello",
    "virtual table": make_database("CREATE VIRTUAL TABLE notes USING fts5(body);"),
}
for label, data in bad_files.items():
    try:
        read_sqlite(data, settings)
    except ValueError as error:
        print(f"{label}: rejected ({error})")
    else:
        raise AssertionError(f"{label} was accepted")
