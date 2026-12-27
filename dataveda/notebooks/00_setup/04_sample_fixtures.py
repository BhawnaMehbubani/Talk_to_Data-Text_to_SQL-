# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
"""Create three synthetic datasets with deliberate quality problems."""

import csv
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path.cwd().parents[1]
OUT = ROOT / "fixtures"
OUT.mkdir(exist_ok=True)

REGIONS = ["North America", "Europe", "Asia Pacific", "Latin America"]
rng = random.Random(42)  # same seed, same data every run

# COMMAND ----------


def day() -> str:
    return (date(2025, 1, 1) + timedelta(days=rng.randrange(365))).isoformat()


def saas(i: int) -> dict:
    return {"customer_id": f"C{i:04}", "email": f"user{i}@example.com",
            "plan": rng.choice(["Basic", "Pro", "Enterprise"]),
            "region": rng.choice(REGIONS), "mrr": rng.choice([29, 99, 499]),
            "signup_date": day()}


def orders(i: int) -> dict:
    return {"order_id": f"O{i:05}", "category": rng.choice(["Books", "Games", "Home"]),
            "region": rng.choice(REGIONS), "revenue": round(rng.uniform(10, 500), 2),
            "order_date": day()}


def churn(i: int) -> dict:
    return {"customer_id": f"C{i:04}", "phone": f"555-01{i % 100:02}",
            "region": rng.choice(REGIONS), "churned": int(rng.random() < 0.2),
            "signup_date": day()}


def add_problems(rows: list[dict], measure: str, date_column: str) -> list[dict]:
    """Inject known defects so later tests have expected answers."""
    rows[1]["region"] = "north america"
    rows[2]["region"] = "North Amercia"
    rows[3][measure] = ""
    rows[4][date_column] = "not-a-date"
    rows[5][date_column] = "2099-01-01"
    return rows + [dict(rows[0]), dict(rows[6])]  # two exact duplicates


# COMMAND ----------

SPECS = {
    "saas_subscriptions": (saas, "mrr", "signup_date"),
    "ecommerce_orders": (orders, "revenue", "order_date"),
    "customer_churn": (churn, "churned", "signup_date"),
}

for name, (make_row, measure, date_column) in SPECS.items():
    rows = add_problems([make_row(i) for i in range(1, 201)], measure, date_column)
    if name == "ecommerce_orders":
        rows[10]["revenue"] = 99999.0  # one outlier
    with (OUT / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    duplicates = len(rows) - len({tuple(r.values()) for r in rows})
    assert (len(rows), duplicates) == (202, 2), name
    print(f"{name}: {len(rows)} rows, {duplicates} duplicates")

# COMMAND ----------

print(OUT)
