"""Label review as a LangGraph graph: screen -> review -> apply, column by column."""

from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.guardrails.pii import redact
from app.ingest.labels import review_column, skip_reason


class ReviewState(TypedDict, total=False):
    queue: list  # (table, column) pairs still to look at
    current: tuple
    eligible: bool
    outcome: tuple  # (new column, changes, unresolved)


def review_labels_graph(dataset, reviewer, model: str,
                        redactor: Callable[[str], str] = redact) -> None:
    """Same effect as `review_labels`: only `tables` change, never `before_tables`."""
    queue = []
    for table, frame in dataset.tables.items():
        dataset.health[table]["label_cleaning"] = {
            "model": model, "changes": [], "unresolved": [], "skipped": []}
        queue += [(table, column) for column in frame.columns]

    def screen(state: ReviewState) -> dict:
        table, column = state["queue"][0]
        profile = dataset.health[table]
        reason = skip_reason(
            column, dataset.tables[table][column], set(profile["date_columns"]),
            set(profile["masked_columns"]), redactor)
        if reason:
            profile["label_cleaning"]["skipped"].append(column)
        return {"current": (table, column), "queue": state["queue"][1:],
                "eligible": reason is None}

    def review(state: ReviewState) -> dict:
        table, column = state["current"]
        series = dataset.tables[table][column]
        return {"outcome": review_column(series, table, column, reviewer)}

    def apply(state: ReviewState) -> dict:
        table, column = state["current"]
        values, changes, unresolved = state["outcome"]
        dataset.tables[table][column] = values
        report = dataset.health[table]["label_cleaning"]
        report["changes"] += changes
        report["unresolved"] += unresolved
        return {}

    def next_column(state: ReviewState) -> str:
        return "screen" if state["queue"] else END

    def after_screen(state: ReviewState) -> str:
        return "review" if state["eligible"] else next_column(state)

    graph = StateGraph(ReviewState)
    graph.add_node("screen", screen)
    graph.add_node("review", review)
    graph.add_node("apply", apply)
    graph.add_edge(START, "screen")
    graph.add_conditional_edges("screen", after_screen, ["review", "screen", END])
    graph.add_edge("review", "apply")
    graph.add_conditional_edges("apply", next_column, ["screen", END])
    if queue:  # up to three steps per column, beyond LangGraph's default limit
        graph.compile().invoke(
            {"queue": queue}, config={"recursion_limit": 3 * len(queue) + 5})
