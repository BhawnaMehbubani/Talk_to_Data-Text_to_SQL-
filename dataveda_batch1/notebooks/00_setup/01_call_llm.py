# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
# MAGIC %pip install -U databricks-openai

# COMMAND ----------

# MAGIC %restart_python

# COMMAND ----------


"""Step 1: call an open-source LLM served by Databricks."""

from typing import Any

from databricks_openai import DatabricksOpenAI

# Change the widget at the top of the notebook to try another model.
dbutils.widgets.text("endpoint", "databricks-gpt-oss-20b")
ENDPOINT = dbutils.widgets.get("endpoint")

SYSTEM_PROMPT = "You write one Databricks SQL SELECT query. Return only the SQL."


def extract_text(content: Any) -> str:
    """Return the answer text from a plain string or a list of content blocks.

    gpt-oss models return reasoning blocks as well as text blocks.
    """
    if isinstance(content, str):
        return content.strip()
    blocks = content or []
    return "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()


def ask_llm(question: str) -> str:
    """Send one question to the serving endpoint and return the reply text."""
    # Inside a notebook the client signs in as you, so no token is needed.
    client = DatabricksOpenAI()
    response = client.chat.completions.create(
        model=ENDPOINT,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
        max_tokens=1000,
        temperature=0,
    )
    answer = extract_text(response.choices[0].message.content)
    if not answer:
        raise RuntimeError("The model returned no text. Try a higher max_tokens.")
    usage = response.usage
    if usage:
        print(f"Tokens in: {usage.prompt_tokens}, out: {usage.completion_tokens}")
    return answer


# COMMAND ----------

print(ask_llm("Table sales(region STRING, revenue DOUBLE). Total revenue by region."))

# COMMAND ----------


