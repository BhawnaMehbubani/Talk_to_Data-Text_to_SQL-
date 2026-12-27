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

waits = []
ledger = new_ledger()
transport = fake(TransportError(429), TransportError(503), GOOD)
ask(Gateway(settings, ledger, transport, redact, sleep=waits.append))
print("waits:", waits)
assert waits == [0.25, 0.5] and len(transport.sent) == 3

transport = fake(TransportError(400), GOOD)
ask(Gateway(settings, new_ledger(), transport, redact, sleep=waits.append))
assert [s["json_mode"] for s in transport.sent] == [True, False]

# COMMAND ----------


def expect(error_type, transport, ledger=None):
    gateway = Gateway(settings, ledger or new_ledger(), transport, redact, sleep=lambda s: None)
    try:
        ask(gateway)
    except error_type as error:
        print(f"{error_type.__name__}: {error} after {len(transport.sent)} call(s)")
        return
    raise AssertionError("No error was raised")


transport = fake(TransportError(401))
expect(AIUnavailable, transport)
assert len(transport.sent) == 1  # a permission error is not retried

transport = fake(("not json", (10, 5)), ("still not json", (10, 5)))
expect(InvalidReply, transport)
assert "rejected" in transport.sent[1]["messages"][-1]["content"]

ledger = new_ledger()
expect(AIUnavailable, fake(*[TransportError(None)] * 3), ledger)
print("reserved cost:", ledger.spent("s1"))
assert ledger.spent("s1") > 0  # timeouts may be billed, so money is reserved
print("Retry checks passed")
