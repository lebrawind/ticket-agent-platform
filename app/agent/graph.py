from __future__ import annotations

import sqlite3
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from app.agent.nodes import (
    AgentDeps,
    make_nodes,
    route_after_approval,
    route_after_risk,
)
from app.agent.state import AgentState


def build_graph(checkpointer: SqliteSaver, deps: AgentDeps | None = None):
    """Build the Week-1 agent graph.

    The graph is deliberately free of LLM/network calls: collector/decider/executor
    are injectable so checkpoint, interrupt/resume and routing can be tested offline.
    """
    deps = deps or AgentDeps.default()
    nodes = make_nodes(deps)

    builder = StateGraph(AgentState)
    for name, fn in nodes.items():
        builder.add_node(name, fn)

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "collect")
    builder.add_edge("collect", "decide")
    builder.add_edge("decide", "risk_gate")
    builder.add_conditional_edges(
        "risk_gate",
        route_after_risk,
        {"human_approval": "human_approval", "execute": "execute"},
    )
    builder.add_conditional_edges(
        "human_approval",
        route_after_approval,
        {"execute": "execute", "finalize": "finalize"},
    )
    builder.add_edge("execute", "finalize")
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer)


def sqlite_saver(path: str = ":memory:") -> SqliteSaver:
    """Create a SQLite checkpointer; ':memory:' is for tests, a file for local dev."""
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    return SqliteSaver(conn)


def thread_config(task_id: str) -> dict:
    return {"configurable": {"thread_id": task_id}}
