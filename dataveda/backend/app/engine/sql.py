"""SQL guard (parse and check) and sandboxed execution."""

import sqlite3
import time

import pandas as pd
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify

from app.core.config import Settings

MAX_JOINS = 5  # [Enhancement] assumed limit
MAX_DEPTH = 3  # [Enhancement] assumed limit
# Functions sqlglot does not model that are still safe to call.
ALLOWED_ANONYMOUS = {"julianday", "strftime", "date", "datetime", "instr", "total", "ifnull"}
DENIED_FUNCTIONS = {"load_extension", "readfile", "writefile", "randomblob", "zeroblob"}
_FORBIDDEN = tuple(
    getattr(exp, name)
    for name in (
        "Insert", "Update", "Delete", "Drop", "Create", "Alter", "Command", "Pragma",
        "Attach", "Detach", "Merge", "TruncateTable", "Into", "Set", "Transaction",
        "Commit", "Rollback", "Copy", "Grant",
    )
    if hasattr(exp, name)
)


def _depth(node: exp.Expression) -> int:
    depth = 0
    while node.parent:
        node = node.parent
        depth += isinstance(node, exp.Select)
    return depth


def validate_sql(sql: str, schema: dict[str, list[str]]) -> None:
    """Raise ValueError unless this is one safe read of known tables and columns."""
    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except SqlglotError as error:
        raise ValueError("The SQL could not be parsed") from error
    if len(statements) != 1 or statements[0] is None:
        raise ValueError("Exactly one statement is allowed")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise ValueError("Only SELECT queries are allowed")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    joins = 0
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN):
            raise ValueError("The query contains a command that is not allowed")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise ValueError("Recursive queries are not allowed")
        if isinstance(node, exp.Table):
            name = node.name.lower()
            if node.db or node.catalog or name.startswith("sqlite_"):
                raise ValueError("Qualified and system tables are not allowed")
            if name not in schema and name not in cte_names:
                raise ValueError(f"Unknown table: {name or 'table function'}")
        if isinstance(node, exp.Anonymous) and node.name.lower() not in ALLOWED_ANONYMOUS:
            raise ValueError(f"Function not allowed: {node.name}")
        if isinstance(node, exp.Join):
            joins += 1
            if not (node.args.get("on") or node.args.get("using")):
                raise ValueError("Every join needs a condition")
        if isinstance(node, exp.Select) and _depth(node) > MAX_DEPTH:
            raise ValueError("The query is nested too deeply")
    if joins > MAX_JOINS:
        raise ValueError("Too many joins")

    try:
        qualify(
            tree.copy(), dialect="sqlite", validate_qualify_columns=True,
            schema={t: {c: "TEXT" for c in cols} for t, cols in schema.items()},
        )
    except SqlglotError as error:
        raise ValueError(f"Unknown or ambiguous column: {error}") from error


def execute_sql(
    sql: str, parameters: list, frames: dict[str, pd.DataFrame], settings: Settings
) -> tuple[pd.DataFrame, bool]:
    """Validate, then run on a throwaway in-memory copy. Returns (rows, truncated)."""
    validate_sql(sql, {name: list(frame.columns) for name, frame in frames.items()})
    db = sqlite3.connect(":memory:")
    try:
        for name, frame in frames.items():
            frame.to_sql(name, db, index=False)
        db.commit()
        db.execute("PRAGMA query_only = ON")
        db.execute("PRAGMA trusted_schema = OFF")

        def authorize(action, first, second, database, source):
            if action == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ:
                known = first in frames or database is None
                system = str(first).startswith("sqlite_")
                return sqlite3.SQLITE_OK if known and not system else sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION:
                allowed = str(second).lower() not in DENIED_FUNCTIONS
                return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_DENY

        steps = 0
        deadline = time.monotonic() + settings.sql_timeout_s

        def watchdog() -> int:
            nonlocal steps
            steps += 1000
            return int(steps > settings.sql_max_vm_instructions or time.monotonic() > deadline)

        db.set_authorizer(authorize)
        db.set_progress_handler(watchdog, 1000)
        try:
            cursor = db.execute(sql, parameters)
            rows = cursor.fetchmany(settings.max_result_rows + 1)
        except sqlite3.Error as error:
            raise ValueError(f"Query failed: {error}") from error
        names = [column[0] for column in cursor.description]
        if len(set(names)) != len(names):
            raise ValueError("Result column names must be unique")
        truncated = len(rows) > settings.max_result_rows
        return pd.DataFrame(rows[: settings.max_result_rows], columns=names), truncated
    finally:
        db.close()
