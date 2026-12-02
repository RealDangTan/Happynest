"""Trace đường đi của graph UNDERSTAND từ checkpoint LangGraph (plan 45).

Mỗi snapshot có `next` (node sắp chạy) + `created_at`: node chạy giữa snapshot i
và i+1; snapshot cuối là node đang chạy (hoặc `waiting` nếu đậu Gate #2).
Chỉ trả tên node/tool/cờ — không nội dung (PII boundary như /trace).
"""

import json
import logging
import threading
from datetime import datetime
from time import monotonic
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)


_MAX_TEXT = 1500


def _clip(text: Any) -> str | None:
    text = str(text).strip() if text is not None else ""
    return (text[:_MAX_TEXT] + "…") if len(text) > _MAX_TEXT else (text or None)


def _lines(items: list[Any], prefix: str) -> str | None:
    rows = [f"{prefix}{i}" for i in items if i]
    return "\n".join(rows) or None


def _detail(node: str, values: dict[str, Any]) -> dict[str, Any]:
    """Kết quả node lấy từ state SAU khi node chạy: cờ tóm tắt + thought/input/output
    để xem như debug (state đã qua Presidio; evidence là aggregate)."""
    out: dict[str, Any] = {}
    if node == "load_context":
        ctx = values.get("product_context") or {}
        out = {"output": _clip(
            f"product: {ctx.get('product_name')}\nschema_fields: {len(ctx.get('schema_fields') or [])}"
            f" · taxonomy: {len(ctx.get('taxonomy') or [])} · clusters: {len(ctx.get('clusters') or [])}")}
    elif node == "planner":
        action = values.get("next_action") or {}
        out = {
            "action": action.get("action"), "tool": action.get("tool"), "iteration": values.get("iteration"),
            "thought": _clip(action.get("objective")),
            "input": _clip(json.dumps(action.get("params"), ensure_ascii=False)) if action.get("params") else None,
        }
    elif node == "dispatch":
        last = (values.get("tool_history") or [{}])[-1]
        ev = (values.get("evidence") or [{}])[-1]
        params = (values.get("next_action") or {}).get("params")
        out = {
            "tool": last.get("tool"), "tool_ok": last.get("ok"),
            "input": _clip(json.dumps(params, ensure_ascii=False)) if params else None,
            "output": _clip(last.get("error") or ev.get("statement")),
        }
    elif node == "evaluator":
        last = (values.get("evaluations") or [{}])[-1]
        supports = [f"[{x.get('strength')}] {x.get('hypothesis')}" for x in last.get("supports") or []]
        thought = "\n".join(filter(None, [
            _lines(supports, "✓ "), _lines(last.get("contradictions") or [], "✗ "),
            _lines(last.get("new_questions") or [], "? "),
            f"⚠ {last['data_quality_warning']}" if last.get("data_quality_warning") else None,
        ]))
        out = {"sufficient": last.get("sufficient_evidence"), "iteration": values.get("iteration"),
               "thought": _clip(thought)}
    elif node == "synthesizer":
        d = values.get("draft_insight") or {}
        limits = "; ".join(d.get("limitations") or [])
        out = {"output": _clip(
            f"{d.get('title')}\n{d.get('finding')}\nconfidence: {d.get('finding_confidence')}"
            + (f"\nlimitations: {limits}" if limits else ""))}
    elif node == "apply_decision":
        dec = values.get("decision") or {}
        out = {"final_status": values.get("final_status"),
               "output": _clip(f"{dec.get('action')}" + (f"\n{dec['reason']}" if dec.get("reason") else ""))}
    return out


def build_steps(snapshots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """snapshots: tăng dần theo thời gian, mỗi phần tử {next: [..], created_at, values, interrupted}."""
    steps: list[dict[str, Any]] = []
    snaps = [s for s in snapshots if not s["next"] or s["next"][0] != "__start__"]
    for i, snap in enumerate(snaps):
        if not snap["next"]:
            continue
        node = snap["next"][0]
        after = snaps[i + 1] if i + 1 < len(snaps) else None
        step: dict[str, Any] = {"seq": len(steps), "node": node, "started_at": snap["created_at"]}
        if after is not None:
            step["status"] = "done"
            step["duration_ms"] = int((after["created_at"] - snap["created_at"]).total_seconds() * 1000)
            step.update(_detail(node, after["values"]))
        else:
            step["status"] = "waiting" if snap.get("interrupted") else "running"
            step["duration_ms"] = None
        steps.append(step)
    return steps


def finish_steps(steps: list[dict[str, Any]], snapshots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Giữ chỗ cho tương thích: snapshot cuối `next` rỗng đã được build_steps coi là xong."""
    return steps


async def _fetch(run_id: UUID) -> list[dict[str, Any]]:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    from app.services.graph_runtime import _conn_string
    from understand_agent.graph import build_graph
    from understand_agent.runner import _thread_config

    async with AsyncPostgresSaver.from_conn_string(_conn_string()) as saver:
        graph = build_graph(saver)
        raw = [s async for s in graph.aget_state_history(_thread_config(run_id), limit=300)]
    out = []
    for s in reversed(raw):
        out.append({
            "next": list(s.next or ()),
            "created_at": datetime.fromisoformat(s.created_at) if isinstance(s.created_at, str) else s.created_at,
            "values": dict(s.values or {}),
            "interrupted": any(getattr(t, "interrupts", None) for t in (s.tasks or ())),
        })
    return out


def graph_shape() -> tuple[list[str], list[dict[str, Any]]]:
    from understand_agent.graph import build_graph

    view = build_graph(None).get_graph()
    nodes = [n for n in view.nodes if n not in ("__start__", "__end__")]
    edges = [
        {"source": e.source, "target": e.target, "conditional": bool(e.conditional)}
        for e in view.edges
        if e.source != "__start__" and e.target != "__end__"
    ]
    return nodes, edges


_CACHE: dict[UUID, tuple[float, list[dict[str, Any]]]] = {}
_LOCK = threading.Lock()


def run_steps(run_id: UUID) -> list[dict[str, Any]]:
    """Các bước của run (cache 2s). Lỗi checkpoint → [] để GET không nổ."""
    from app.services.graph_runtime import ensure_checkpointer_ready, run_on_selector_loop

    with _LOCK:
        hit = _CACHE.get(run_id)
        if hit and hit[0] > monotonic():
            return hit[1]
    try:
        if not ensure_checkpointer_ready():
            return []
        snaps = run_on_selector_loop(lambda: _fetch(run_id))
        steps = finish_steps(build_steps(snaps), snaps)
    except Exception:  # noqa: BLE001
        logger.exception("graph trace fail run=%s", run_id)
        return []
    with _LOCK:
        if len(_CACHE) >= 128:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[run_id] = (monotonic() + 2, steps)
    return steps
