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

import tempfile

from langsmith import tracing_context

from app.core.config import get_settings
from app.finops.ledger import Ledger
from app.guardrails.pii import redact
from app.ingest.label_graph import review_labels_graph
from app.ingest.labels import LABEL_SYSTEM, LabelReview, review_labels
from app.ingest.loader import ingest
from app.llm.gateway import Gateway
from app.llm.langchain_transport import langchain_transport
from app.llm.router import route
from app.observability.tracing import build_client, traced

API_URL = "https://aws.api.smith.langchain.com"
client = build_client(dbutils.secrets.get("dataveda", "langsmith_api_key"), API_URL, redact)

settings = get_settings()
content = (ROOT / "fixtures" / "ecommerce_orders.csv").read_bytes()
gateway = Gateway(settings, Ledger(Path(tempfile.mkdtemp()) / "finops.db"),
                  langchain_transport(settings), redact)
model = route("label_review", settings)


def make_reviewer(fingerprint: str):
    call = gateway.bind("demo", fingerprint)

    def reviewer(payload: dict) -> LabelReview:
        body = {**payload, "response_schema": LabelReview.model_json_schema()}
        return LabelReview.model_validate(call(model, LABEL_SYSTEM, body))

    return reviewer


# COMMAND ----------

with_graph = ingest(content, "ecommerce_orders.csv", settings)
with traced(client, "dataveda"):
    review_labels_graph(with_graph, make_reviewer(with_graph.fingerprint), model)
report = with_graph.health["ecommerce_orders"]["label_cleaning"]
for key, value in report.items():
    print(key, value)

# COMMAND ----------

plain = ingest(content, "ecommerce_orders.csv", settings)
review_labels(plain, make_reviewer(plain.fingerprint), model)

table = "ecommerce_orders"
other = plain.health[table]["label_cleaning"]
print("graph:", report["changes"], report["unresolved"])
print("plain:", other["changes"], other["unresolved"])
assert with_graph.tables[table].shape == plain.tables[table].shape
assert with_graph.before_tables[table]["region"].nunique() > (
    with_graph.tables[table]["region"].nunique())  # originals kept for Before
assert report["changes"]
client.flush()
print("Label review graph checks passed")
