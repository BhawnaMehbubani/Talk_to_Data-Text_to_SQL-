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

from app.engine.sql import validate_sql

SCHEMA = {"orders": ["region", "revenue"]}

# COMMAND ----------

allowed = [
    "SELECT region, SUM(revenue) AS total FROM orders GROUP BY region ORDER BY total",
    "WITH t AS (SELECT region FROM orders) SELECT region FROM t",
    "SELECT region FROM orders UNION SELECT region FROM orders",
]
for sql in allowed:
    validate_sql(sql, SCHEMA)
    print("ALLOW", sql)

# COMMAND ----------

blocked = [
    "DROP TABLE orders",
    "SELECT region FROM orders; DELETE FROM orders",
    "SELECT * FROM sqlite_master",
    "SELECT * FROM main.orders",
    "SELECT salary FROM orders",
    "SELECT load_extension('x')",
    "SELECT a.region FROM orders a, orders b",
    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT n FROM r",
    "PRAGMA table_info(orders)",
]
for sql in blocked:
    try:
        validate_sql(sql, SCHEMA)
    except ValueError as error:
        print("BLOCK", sql, "|", str(error)[:60])
    else:
        raise AssertionError(f"Allowed: {sql}")
print("SQL guard checks passed")
