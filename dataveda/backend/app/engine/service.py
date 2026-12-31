"""Run a typed plan, with bounded repair when it fails."""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

import pandas as pd

from app.core.config import Settings
from app.engine.findings import (
    aggregation_for_sql, caveats, compute_findings, narrate,
)
from app.engine.models import Plan
from app.engine.operations import run_op
from app.engine.planner import PLANNER_SYSTEM, plan_with_model, template_plan
from app.engine.sql import execute_sql
from app.guardrails.policy import inspect
from app.llm.router import route
from app.profile.service import schema_context

MAX_REPAIRS = 2  # initial attempt plus at most two replacements
MAX_ERROR_CHARS = 180


@dataclass
class Execution:
    """The outcome of running a plan, including every failed attempt."""

    rows: pd.DataFrame
    plan: Plan
    truncated: bool = False
    info: dict = field(default_factory=dict)
    repairs: list[dict] = field(default_factory=list)


class ExecutionFailed(ValueError):
    """All attempts failed. `repairs` holds the trail."""

    def __init__(self, repairs: list[dict]) -> None:
        super().__init__("The plan could not be executed")
        self.repairs = repairs


def execute_plan(
    plan: Plan, frames: dict[str, pd.DataFrame], settings: Settings
) -> Execution:
    """Send a plan to the matching trusted executor."""
    if plan.kind == "sql":
        rows, truncated = execute_sql(plan.sql, plan.parameters, frames, settings)
        return Execution(rows, plan, truncated)
    if plan.kind == "python":
        rows, info, truncated = run_op(plan, frames, settings)
        return Execution(rows, plan, truncated, info)
    rows = pd.DataFrame(
        [{"table": name, "rows": len(f), "columns": len(f.columns)}
         for name, f in frames.items()]
    )
    return Execution(rows, plan)


def execute_with_repair(
    plan: Plan, frames: dict[str, pd.DataFrame], settings: Settings,
    repair: Callable[[Plan, str], Plan] | None, redactor: Callable[[str], str],
) -> Execution:
    """Execute; on failure ask `repair` for a new plan, at most MAX_REPAIRS times.

    An empty result is a valid answer and is never "repaired", because a repair
    could quietly loosen the user's filter.
    """
    trail: list[dict] = []
    current: Plan | None = plan
    error = ""
    for attempt in range(1, MAX_REPAIRS + 2):
        if current is not None:
            try:
                result = execute_plan(current, frames, settings)
                result.repairs = trail
                return result
            except ValueError as failure:
                error = redactor(str(failure))[:MAX_ERROR_CHARS]
        trail.append({
            "attempt": attempt,
            "plan": current.model_dump() if current else None,
            "error": error,
        })
        if repair is None or attempt > MAX_REPAIRS:
            break
        previous = current or plan
        try:
            current = repair(previous, error)  # validated again when executed
        except ValueError as failure:  # the model returned an invalid plan
            current = None
            error = redactor(str(failure))[:MAX_ERROR_CHARS]
    raise ExecutionFailed(trail)


def ask(dataset, question: str, settings: Settings, call, redactor,
        ledger, session: str) -> dict:
    """One question from start to finish. `call(model, system, payload) -> dict`."""
    started = time.perf_counter()
    safe = redactor(question.strip())
    answer = {"id": uuid.uuid4().hex, "question": safe, "dataset": dataset.name,
              "repairs": []}

    def done(status: str, **fields) -> dict:
        latency = round((time.perf_counter() - started) * 1000)
        return {**answer, "status": status, "latency_ms": latency, **fields}

    if not 1 <= len(safe) <= settings.max_question_chars:
        return done("unsupported", message="Question length is out of range")
    rule = inspect(safe)
    if rule:
        ledger.record_audit(session=session, rule=rule, action="blocked", text=safe)
        return done("blocked", message="This request is not allowed.")

    context = schema_context(dataset.health)
    plan = template_plan(safe, dataset.health, settings.max_result_rows)
    used_ai = plan is None

    def repair(previous: Plan, error: str) -> Plan:
        nonlocal used_ai
        used_ai = True
        payload = {"question": safe, "schema": context, "error": error,
                   "prior_plan": previous.model_dump(),
                   "response_schema": Plan.model_json_schema()}
        return Plan.model_validate(
            call(route("repair", settings), PLANNER_SYSTEM, payload)
        )

    try:
        if plan is None:
            plan = plan_with_model(safe, context, call, settings)
        result = execute_with_repair(plan, dataset.tables, settings, repair, redactor)
    except ExecutionFailed as failure:
        return done("unsupported", message=str(failure), repairs=failure.repairs)
    except Exception as error:  # model outage, refusal or invalid plan
        return done("unsupported", message=redactor(str(error))[:MAX_ERROR_CHARS])

    fields = success_fields(result, dataset, settings, call, used_ai)
    if not used_ai:
        ledger.record_avoided(session)
    return done("success", **fields)


def success_fields(result: Execution, dataset, settings: Settings, call,
                   used_ai: bool) -> dict:
    """Everything a successful answer contains. Shared with the LangGraph flow."""
    from app.engine.impact import quality_impact  # impact imports this module

    plan = result.plan
    aggregation = (aggregation_for_sql(plan.sql) if plan.kind == "sql"
                   else result.info.get("aggregation", "metadata"))
    facts = compute_findings(result.rows, aggregation, result.info)
    narrative, source = " ".join(facts), "computed"
    if used_ai:
        narrative, source = narrate(facts, call, route("narration", settings))
    profile = dataset.health[next(iter(dataset.health))]
    return dict(
        title=plan.title, path="ai" if used_ai else "deterministic",
        plan=plan.model_dump(), rows=result.rows.to_dict("records"),
        row_count=len(result.rows), findings=facts, narrative=narrative,
        narrative_source=source, truncated=result.truncated,
        caveats=caveats(result.rows, profile, result.truncated),
        repairs=result.repairs,
        quality_impact=quality_impact(result, dataset.before_tables, settings),
    )
