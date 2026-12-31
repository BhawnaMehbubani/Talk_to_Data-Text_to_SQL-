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

from databricks_langchain import ChatDatabricks
from langchain_core.prompts import ChatPromptTemplate
from langsmith import traceable

from app.core.config import get_settings
from app.guardrails.pii import redact
from app.llm.gateway import extract_text
from app.observability.tracing import traced, tracer_from_secret

settings = get_settings()
tracer = tracer_from_secret(dbutils, settings.langsmith_api_url, redact)
PROJECT = settings.langsmith_project

# COMMAND ----------

"""Step 1: call an open-source model through LangChain."""

dbutils.widgets.removeAll()
dbutils.widgets.text("endpoint", settings.llm_model_simple)
ENDPOINT = dbutils.widgets.get("endpoint")

prompt = ChatPromptTemplate.from_messages([
    ("system", "You write one Databricks SQL SELECT query. Return only the SQL."),
    ("human", "{question}"),
])
llm = ChatDatabricks(endpoint=ENDPOINT, temperature=0, max_tokens=2000)
chain = prompt | llm


@traceable(run_type="chain", name="write_sql")
def write_sql(question: str) -> dict:
    reply = chain.invoke({"question": question})
    usage = reply.usage_metadata
    print(f"Tokens in: {usage['input_tokens']}, out: {usage['output_tokens']}")
    return {"sql": extract_text(reply.content), "status": "success"}


# COMMAND ----------

with traced(tracer, PROJECT):
    result = write_sql("Table sales(region STRING, revenue DOUBLE). Total revenue by region.")
tracer.flush()
print(result["sql"])
assert "select" in result["sql"].lower()
print("LangChain call passed")
