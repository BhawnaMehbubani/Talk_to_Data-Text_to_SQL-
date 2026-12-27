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

transport = fake(GOOD, GOOD, GOOD)
gateway = Gateway(settings, new_ledger(), transport, redact)

ask(gateway)
ask(gateway, question="total   REVENUE")   # same question, but the message text differs
ask(gateway, question="Total revenue")     # identical: served from the cache
ask(gateway, fingerprint="data-2")         # new data: must not reuse the answer
for entry in gateway.calls:
    print(entry)
assert [c["cache_hit"] for c in gateway.calls] == [False, False, True, False]

# COMMAND ----------

live = Gateway(settings, new_ledger(), databricks_transport(settings), redact)
print(ask(live), ask(live))
for entry in live.calls:
    print(entry)
assert live.calls[-1]["cache_hit"] and live.calls[-1]["cost"] == 0
print("Cache checks passed")
