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

from app.core.config import get_settings
from app.finops.ledger import Ledger
from app.guardrails.pii import redact
from app.llm.gateway import (
    AIUnavailable, Gateway, InvalidReply, TransportError, databricks_transport,
)

settings = get_settings()
GOOD = ("{\"relevant\": true}", (100, 10))


def new_ledger() -> Ledger:
    return Ledger(Path(tempfile.mkdtemp()) / "finops.db")


def fake(*replies):
    """A transport that returns or raises the given items in turn."""
    queue, sent = list(replies), []

    def send(model, messages, max_tokens, json_mode):
        sent.append({"model": model, "messages": messages, "max": max_tokens,
                     "json_mode": json_mode})
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    send.sent = sent
    return send


def ask(gateway, session="s1", fingerprint="data-1", question="Total revenue"):
    return gateway.bind(session, fingerprint)(
        settings.llm_model_simple,
        'Is this about data analysis? Reply as {"relevant": true} or {"relevant": false}.',
        {"question": question})

# COMMAND ----------

from app.finops.estimator import cost, count_tokens

messages = [{"role": "user", "content": "Total revenue by region"}]
tokens, approximate = count_tokens(messages)
print("tokens:", tokens, "| approximate:", approximate)
for model in (settings.llm_model_simple, settings.llm_model_complex):
    print(f"{model}: upper bound ${cost(model, tokens, settings.llm_max_output_tokens):.6f}")

assert abs(cost(settings.llm_model_simple, 1_000_000, 0) - 0.07) < 1e-9

# COMMAND ----------

transport = fake(GOOD)
tight = settings.model_copy(update={"finops_session_budget_usd": 0.0000001})
try:
    ask(Gateway(tight, new_ledger(), transport, redact))
except AIUnavailable as error:
    print("Blocked:", error)
else:
    raise AssertionError("The budget was ignored")
assert not transport.sent  # nothing was sent, so nothing was spent
print("Estimator checks passed")
