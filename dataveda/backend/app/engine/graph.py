"""The question flow as a LangGraph state machine.

screen -> plan -> execute -> respond, with a bounded execute <-> repair loop.
"""

import time
import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.core.config import Settings
from app.engine.models import Plan
from app.engine.planner import PLANNER_SYSTEM, plan_with_model, template_plan
from app.engine.service import (
    MAX_ERROR_CHARS, MAX_REPAIRS, execute_plan, success_fields,
)
from app.guardrails.policy import inspect
from app.llm.router import route
from app.profile.service import schema_context


class FlowState(TypedDict, total=False):
    question: str  # already redacted
    status: str  # set once the flow has an outcome
    message: str
    plan: object
    sql: str  # copy for tracing
    result: object
    used_ai: bool
    error: str
    attempt: int
    repairs: list
    fields: dict


def build_graph(dataset, settings: Settings, call, redactor, ledger, session: str):
    """Compile the graph. Services are captured here, not stored in the state."""
    context = schema_context(dataset.health)

    def unsupported(message: str) -> dict:
        return {"status": "unsupported", "message": redactor(message)[:MAX_ERROR_CHARS]}

    def screen(state: FlowState) -> dict:
        question = state["question"]
        if not 1 <= len(question) <= settings.max_question_chars:
            return unsupported("Question length is out of range")
        rule = inspect(question)
        if rule:
            ledger.record_audit(session=session, rule=rule, action="blocked", text=question)
            return {"status": "blocked", "message": "This request is not allowed."}
        return {"attempt": 1, "repairs": []}

    def plan_node(state: FlowState) -> dict:
        plan = template_plan(state["question"], dataset.health, settings.max_result_rows)
        used_ai = plan is None
        if used_ai:
            try:
                plan = plan_with_model(state["question"], context, call, settings)
            except Exception as error:  # outage, refusal or invalid plan
                return unsupported(str(error))
        return {"plan": plan, "sql": plan.sql or "", "used_ai": used_ai, "error": ""}

    def execute(state: FlowState) -> dict:
        error = state.get("error", "")
        if not error:  # a failed repair leaves its error and no new plan
            try:
                return {"result": execute_plan(state["plan"], dataset.tables, settings)}
            except ValueError as failure:
                error = redactor(str(failure))[:MAX_ERROR_CHARS]
        trail = state["repairs"] + [{
            "attempt": state["attempt"], "error": error,
            "plan": None if state.get("error") else state["plan"].model_dump(),
        }]
        update = {"repairs": trail, "error": error}
        if state["attempt"] > MAX_REPAIRS:
            update.update(unsupported("The plan could not be executed"))
        return update

    def repair(state: FlowState) -> dict:
        payload = {"question": state["question"], "schema": context,
                   "error": state["error"], "prior_plan": state["plan"].model_dump(),
                   "response_schema": Plan.model_json_schema()}
        update = {"attempt": state["attempt"] + 1, "used_ai": True}
        try:
            plan = Plan.model_validate(
                call(route("repair", settings), PLANNER_SYSTEM, payload))
        except ValueError as failure:  # invalid replacement: counts as an attempt
            return {**update, "error": redactor(str(failure))[:MAX_ERROR_CHARS]}
        except Exception as failure:  # the model cannot be used at all
            return {**update, **unsupported(str(failure))}
        return {**update, "plan": plan, "sql": plan.sql or "", "error": ""}

    def respond(state: FlowState) -> dict:
        result = state["result"]
        result.repairs = state["repairs"]
        fields = success_fields(result, dataset, settings, call, state["used_ai"])
        if not state["used_ai"]:
            ledger.record_avoided(session)
        return {"status": "success", "fields": fields}

    def stop_or(next_node: str):
        return lambda state: END if state.get("status") else next_node

    graph = StateGraph(FlowState)
    for name, node in [("screen", screen), ("plan", plan_node), ("execute", execute),
                       ("repair", repair), ("respond", respond)]:
        graph.add_node(name, node)
    graph.add_edge(START, "screen")
    graph.add_conditional_edges("screen", stop_or("plan"), ["plan", END])
    graph.add_conditional_edges("plan", stop_or("execute"), ["execute", END])
    graph.add_conditional_edges(
        "execute",
        lambda s: END if s.get("status") else "respond" if s.get("result") else "repair",
        ["respond", "repair", END],
    )
    graph.add_conditional_edges("repair", stop_or("execute"), ["execute", END])
    graph.add_edge("respond", END)
    return graph.compile()


def ask_graph(dataset, question: str, settings: Settings, call, redactor,
              ledger, session: str) -> dict:
    """Same arguments and answer shape as `ask`."""
    started = time.perf_counter()
    safe = redactor(question.strip())
    graph = build_graph(dataset, settings, call, redactor, ledger, session)
    state = graph.invoke({"question": safe})
    answer = {"id": uuid.uuid4().hex, "question": safe, "dataset": dataset.name,
              "status": state["status"], "repairs": state.get("repairs", []),
              "latency_ms": round((time.perf_counter() - started) * 1000)}
    if state["status"] == "success":
        answer.update(state["fields"])
    else:
        answer["message"] = state["message"]
    return answer
