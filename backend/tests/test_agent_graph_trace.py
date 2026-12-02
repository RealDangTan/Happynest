from datetime import datetime, timedelta, timezone

from app.services.agent_graph_trace import build_steps, finish_steps

T0 = datetime(2026, 12, 3, tzinfo=timezone.utc)


def snap(sec, nxt, interrupted=False, **values):
    return {"next": nxt, "created_at": T0 + timedelta(seconds=sec), "values": values, "interrupted": interrupted}


def test_steps_done_and_running():
    snaps = [
        snap(0, ["__start__"]),
        snap(1, ["load_context"]),
        snap(3, ["planner"], iteration=0),
        snap(4, ["dispatch"], next_action={"action": "tool", "tool": "aggregate_feedback"}, iteration=0),
    ]
    steps = build_steps(snaps)
    assert [s["node"] for s in steps] == ["load_context", "planner", "dispatch"]
    assert steps[0]["duration_ms"] == 2000 and steps[0]["status"] == "done"
    assert steps[1]["tool"] == "aggregate_feedback" and steps[1]["action"] == "tool"
    assert steps[2]["status"] == "running" and steps[2]["duration_ms"] is None


def test_waiting_at_gate_and_finish():
    snaps = [snap(0, ["persist_insight"], interrupted=True)]
    assert build_steps(snaps)[0]["status"] == "waiting"
    done = [snap(0, ["apply_decision"]), snap(2, [], final_status="approved")]
    steps = finish_steps(build_steps(done), done)
    assert steps[0]["status"] == "done"
