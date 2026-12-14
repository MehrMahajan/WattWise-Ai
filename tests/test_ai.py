"""AI assistant tests. The Claude API is replaced with a fake client, so no key or network is needed."""

from types import SimpleNamespace as NS

import pytest

from wattwise import ai, engine
from tests.test_engine import make_site


@pytest.fixture
def site():
    s = make_site(devices=[{"name": "Bedroom AC", "watts": 1500, "hours": 8},
                           {"name": "Tube lights", "watts": 40, "hours": 6, "quantity": 6}],
                  readings=[("2026-09", 300), ("2026-10", 320), ("2026-11", 420)])
    return s


@pytest.mark.parametrize("name, args", [
    ("get_overview", {}), ("get_history", {"months": 2}), ("get_breakdown", {"by": "device"}),
    ("get_breakdown", {"by": "category"}), ("get_breakdown", {"by": "area"}), ("get_breakdown", {"by": "floor"}),
    ("get_anomalies", {}), ("get_forecast", {"months": 3}), ("get_recommendations", {"limit": 3}),
    ("run_what_if", {"changes": [{"device_id": 1, "hours": 4, "watts": None, "quantity": None}],
                     "ac_setpoint_up": 1, "peak_shave_percent": 0}),
    ("get_peak_demand", {}), ("calculate_bill", {"units": 250, "peak_kw": None, "budget": 2000}),
])
def test_every_tool_runs(site, name, args):
    """Each of the 9 AI tools runs on sample data without crashing."""
    import json
    json.dumps(ai.run_tool(name, args, site, engine.snapshot(site)), default=str)


def test_tool_schemas_are_strict():
    for tool in ai.TOOLS:
        schema = tool["input_schema"]
        assert tool["strict"] and schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])


def test_tool_loop_runs_tools_then_answers(site, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    calls = []

    def fake_create(client, **kwargs):
        calls.append(kwargs["messages"])
        if len(calls) == 1:
            return NS(stop_reason="tool_use", content=[
                NS(type="tool_use", id="t1", name="get_overview", input={}),
                NS(type="tool_use", id="t2", name="get_forecast", input={"months": 1})])
        results = kwargs["messages"][-1]["content"]
        assert [r["tool_use_id"] for r in results] == ["t1", "t2"]     # both results in one message
        return NS(stop_reason="end_turn", content=[NS(type="text", text="**420 kWh** this month.")])

    monkeypatch.setattr(ai, "_create", fake_create)
    monkeypatch.setattr(ai, "_client", lambda: object())
    out = ai.chat(site, engine.snapshot(site), [], "How am I doing?")
    assert out["mode"] == "ai" and out["answer"] == "**420 kWh** this month."
    assert out["tools"] == ["get_overview", "get_forecast"]


def test_bad_tool_input_is_reported_not_raised(site, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    replies = iter([
        NS(stop_reason="tool_use", content=[NS(type="tool_use", id="t1", name="no_such_tool", input={})]),
        NS(stop_reason="end_turn", content=[NS(type="text", text="Sorry.")]),
    ])
    seen = []

    def fake_create(client, **kwargs):
        seen.append(kwargs["messages"][-1])
        return next(replies)

    monkeypatch.setattr(ai, "_create", fake_create)
    monkeypatch.setattr(ai, "_client", lambda: object())
    assert ai.chat(site, engine.snapshot(site), [], "x")["answer"] == "Sorry."
    assert seen[-1]["content"][0]["is_error"] is True


def test_refusal_is_handled(site, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(ai, "_create", lambda client, **kw: NS(stop_reason="refusal", content=[]))
    monkeypatch.setattr(ai, "_client", lambda: object())
    assert "can't help" in ai.chat(site, engine.snapshot(site), [], "x")["answer"]


def test_offline_answers_cover_common_questions(site):
    snap = engine.snapshot(site)
    for question, tool in [("what if I use the AC less", "run_what_if"), ("predict next month", "get_forecast"),
                           ("compare with last month", "get_history"), ("any wastage?", "get_anomalies"),
                           ("how can I save money", "get_recommendations"), ("what is my score", "get_overview"),
                           ("hello", "get_overview")]:
        out = ai.offline_answer(site, snap, question)
        assert tool in out["tools"] and out["answer"], question
