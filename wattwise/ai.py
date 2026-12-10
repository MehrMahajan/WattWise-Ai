"""AI Energy Assistant.

Claude never does the arithmetic itself: it calls tools that run the WattWise engine on the
user's real data, then explains the results. This keeps every number correct and traceable.

If no API key is configured (or the API is unreachable) an offline analyst answers common
questions from the same engine, so the app always works in a demo.
"""

import json
import logging
import os

from . import engine

log = logging.getLogger(__name__)

MODEL = os.environ.get("WATTWISE_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("WATTWISE_EFFORT", "medium")
MAX_TOOL_ROUNDS = 8


# ---------------------------------------------------------------------------- tools
def _schema(properties=None, required=None):
    properties = properties or {}
    return {"type": "object", "properties": properties,
            "required": required if required is not None else list(properties),
            "additionalProperties": False}


TOOLS = [
    {"name": "get_overview",
     "description": "Headline figures for the site: latest monthly units and bill (with breakdown), change vs "
                    "previous month, efficiency score and reasons, intensity vs benchmark, budget status and "
                    "top consumers. Call this first for any general question.",
     "input_schema": _schema()},
    {"name": "get_history",
     "description": "Monthly meter history: units, bill, % change, and sector extras (production, occupancy, "
                    "peak kW, intensity). Use for comparisons between months.",
     "input_schema": _schema({"months": {"type": "integer", "description": "How many recent months (1-24)."}})},
    {"name": "get_breakdown",
     "description": "Where the electricity goes. by='device' lists every device/machine with its id, kWh, share "
                    "and cost; 'category' groups by type (AC, lighting, motors...); 'area' lists rooms, floors, "
                    "common areas or production lines; 'floor' totals per floor.",
     "input_schema": _schema({"by": {"type": "string", "enum": ["device", "category", "area", "floor"]}})},
    {"name": "get_anomalies",
     "description": "Unusual consumption detected by rules: spikes, devices running too long, rooms far above "
                    "their peers, vacant rooms consuming, rising energy per unit produced, demand near contract, "
                    "night base load, unexplained consumption. Each item explains its numbers.",
     "input_schema": _schema()},
    {"name": "get_forecast",
     "description": "Forecast of the next months' units and bills with an 80% range, trend direction and method.",
     "input_schema": _schema({"months": {"type": "integer", "description": "Months ahead (1-6)."}})},
    {"name": "get_recommendations",
     "description": "Ranked savings actions with kWh saved, money saved per month and year, implementation cost, "
                    "payback months and CO2 avoided.",
     "input_schema": _schema({"limit": {"type": "integer", "description": "Max items (1-15)."}})},
    {"name": "run_what_if",
     "description": "Simulate changes without saving them and return units and bill before/after, monthly and "
                    "yearly savings. Use device ids from get_breakdown(by='device'). Pass null for anything "
                    "that should not change.",
     "input_schema": _schema({
         "changes": {"type": "array", "items": _schema({
             "device_id": {"type": "integer"},
             "hours": {"type": ["number", "null"], "description": "New hours per day (0-24)."},
             "watts": {"type": ["number", "null"], "description": "New watts per unit (e.g. after an upgrade)."},
             "quantity": {"type": ["integer", "null"]},
         })},
         "ac_setpoint_up": {"type": "number", "description": "Degrees C to raise every AC's setpoint (0-6)."},
         "peak_shave_percent": {"type": "number", "description": "Percent cut in peak kW demand (0-50)."},
     })},
    {"name": "get_peak_demand",
     "description": "Peak demand analysis: peak kW and when, average load, load factor, hourly profile, night "
                    "base load and use of contract demand. Most relevant for industry and hotels.",
     "input_schema": _schema()},
    {"name": "calculate_bill",
     "description": "Exact bill for a given number of units using this site's tariff (slabs, fixed charge, "
                    "demand charge, tax). Also returns the most units that fit a budget if budget is given.",
     "input_schema": _schema({"units": {"type": "number"},
                              "peak_kw": {"type": ["number", "null"]},
                              "budget": {"type": ["number", "null"]}})},
]
for _tool in TOOLS:
    _tool["strict"] = True


def run_tool(name, args, site, snap):
    """Execute one tool against the engine and return a JSON-serialisable result."""
    if name == "get_overview":
        return {
            "site": snap["site"], "month": snap["latest_month"], "units": snap["units"],
            "units_source": snap["units_source"], "bill": snap["bill"], "change_percent": snap["change"],
            "score": snap["score"], "intensity": snap["intensity"], "budget": snap["budget_status"],
            "co2_kg": snap["co2_kg"], "top_devices": snap["devices"][:5], "top_categories": snap["categories"][:5],
            "issues_found": len(snap["anomalies"]), "savings_potential_per_month": snap["savings_potential"],
        }
    if name == "get_history":
        months = max(1, min(int(args.get("months") or 12), 24))
        return snap["series"][-months:]
    if name == "get_breakdown":
        by = args.get("by", "device")
        if by == "device":
            return snap["devices"]
        if by == "category":
            return snap["categories"]
        if by == "floor":
            return snap.get("floors") or engine.floor_breakdown(site) or "This site has no floors set up."
        areas = snap.get("areas")
        return sorted(areas, key=lambda a: -a["kwh"]) if areas else "This site has no areas set up."
    if name == "get_anomalies":
        return snap["anomalies"] or "No anomalies detected."
    if name == "get_forecast":
        months = max(1, min(int(args.get("months") or 3), 6))
        return engine.forecast(site["readings"], site["tariff"], months, engine.current_peak(site))
    if name == "get_recommendations":
        return snap["recommendations"][: max(1, min(int(args.get("limit") or 8), 15))]
    if name == "run_what_if":
        ids = {d["id"] for d in site["devices"]}
        changes = [c for c in args.get("changes") or [] if c.get("device_id") in ids]
        for c in changes:
            if c.get("hours") is not None:
                c["hours"] = max(0, min(float(c["hours"]), 24))
        return engine.what_if(site, changes,
                              ac_setpoint_up=max(0, min(float(args.get("ac_setpoint_up") or 0), 6)),
                              peak_shave_percent=max(0, min(float(args.get("peak_shave_percent") or 0), 50)))
    if name == "get_peak_demand":
        return engine.peak_analysis(site)
    if name == "calculate_bill":
        result = {"bill": engine.calculate_bill(float(args["units"]), site["tariff"], args.get("peak_kw"))}
        if args.get("budget"):
            result["max_units_for_budget"] = engine.units_for_budget(float(args["budget"]), site["tariff"],
                                                                     args.get("peak_kw"))
        return result
    raise ValueError(f"Unknown tool {name}")


# ---------------------------------------------------------------------------- prompts
SECTOR_FOCUS = {
    "home": "a household. Focus on appliances, habits, slab tariffs and the monthly bill.",
    "hospitality": "a hotel or resort. Focus on rooms and floors, occupied vs vacant rooms, guest comfort, "
                   "AC/HVAC, water heating, kitchens and laundry, and energy per occupied room.",
    "hostel": "a college hostel or PG. Focus on floors and rooms, common areas, resident behaviour, "
              "fans/lights/water heaters, and energy per resident.",
    "industry": "a factory or manufacturing unit. Focus on machines, energy per unit produced, peak demand "
                "and demand charges, night base load, compressed air, motors and VFDs.",
}

SYSTEM_PROMPT = """You are WattWise AI, an energy analyst built into the WattWise energy management platform.
You are talking to the person who manages {name}, which is {focus}

How you work:
- Every number you state must come from a tool result in this conversation. Never estimate or invent figures; if
  the data needed is missing, say what the user should add (readings, devices, rooms, production, load profile).
- Use tools first, then answer. Call several tools at once when you need several facts.
- Money is in {currency}. Energy is in kWh ("units"). Round sensibly.
- Explain why: link each recommendation to the specific data that supports it (device, room, month, kWh).
- For what-if questions, use run_what_if rather than doing the arithmetic yourself.
- Be concise and practical: short paragraphs or bullet lists, bold the key figures, and end with the one or two
  actions that matter most. Use Markdown. No tables wider than 5 columns.
- Stay on topic (energy, electricity, bills, equipment, sustainability for this site). Politely decline anything else."""


def _system(site, currency):
    return SYSTEM_PROMPT.format(name=site["name"], focus=SECTOR_FOCUS[site["sector"]], currency=currency)


# ---------------------------------------------------------------------------- client
def ai_available():
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def _client():
    import anthropic
    return anthropic.Anthropic(max_retries=2, timeout=120)


def _create(client, **kwargs):
    """One Messages API call. Server-side fallback keeps answers flowing if the model declines a request."""
    return client.beta.messages.create(
        model=MODEL, max_tokens=16000,
        output_config={"effort": EFFORT},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        **kwargs)


def _text(response):
    return "\n\n".join(b.text for b in response.content if b.type == "text").strip()


def chat(site, snap, history, question, currency="₹"):
    """Answer a question. `history` is a list of {"role", "content"} text turns.

    Returns {"answer": markdown, "tools": [names], "mode": "ai" | "offline", "note": str?}
    """
    if not ai_available():
        return {**offline_answer(site, snap, question, currency), "mode": "offline",
                "note": "Offline analyst — add ANTHROPIC_API_KEY to .env for the full AI assistant."}

    import anthropic

    messages = [{"role": m["role"], "content": m["content"]} for m in history[-12:]]
    messages.append({"role": "user", "content": question})
    tools_used = []
    try:
        client = _client()
        for _ in range(MAX_TOOL_ROUNDS):
            response = _create(client, system=_system(site, currency), tools=TOOLS, messages=messages)

            if response.stop_reason == "refusal":
                return {"answer": "I can't help with that request. Ask me about this site's energy use, bills "
                                  "or savings.", "tools": tools_used, "mode": "ai"}
            if response.stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": response.content})
                continue
            if response.stop_reason != "tool_use":
                answer = _text(response)
                if response.stop_reason == "max_tokens":
                    answer += "\n\n_(Answer was cut short — ask me to continue.)_"
                return {"answer": answer or "I couldn't produce an answer — please try rephrasing.",
                        "tools": tools_used, "mode": "ai"}

            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                tools_used.append(block.name)
                try:
                    output = run_tool(block.name, dict(block.input), site, snap)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": json.dumps(output, default=str)})
                except Exception as exc:  # report tool errors back to the model instead of crashing
                    log.exception("tool %s failed", block.name)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": f"Error: {exc}", "is_error": True})
            messages.append({"role": "user", "content": results})
        return {"answer": "That needed more steps than I allow in one answer. Try a more specific question.",
                "tools": tools_used, "mode": "ai"}

    except anthropic.AuthenticationError:
        note = "The API key was rejected — check ANTHROPIC_API_KEY in .env. Showing the offline analyst."
    except anthropic.RateLimitError:
        note = "The AI service is busy (rate limited). Showing the offline analyst."
    except anthropic.APIStatusError as exc:
        log.warning("Claude API error %s: %s", exc.status_code, exc.message)
        note = f"The AI service returned an error ({exc.status_code}). Showing the offline analyst."
    except anthropic.APIConnectionError:
        note = "Couldn't reach the AI service (no internet?). Showing the offline analyst."
    return {**offline_answer(site, snap, question, currency), "mode": "offline", "note": note}


def ai_report_summary(site, snap, currency="₹"):
    """Executive summary for the monthly report. Falls back to a template without an API key."""
    if not ai_available():
        return offline_summary(snap, currency), "offline"
    import anthropic

    data = {k: snap[k] for k in ("site", "latest_month", "units", "bill", "change", "intensity", "score",
                                 "budget_status", "co2_kg")}
    data.update(top_devices=snap["devices"][:8], anomalies=snap["anomalies"][:8],
                recommendations=snap["recommendations"][:6], forecast=snap["forecast"],
                history=snap["series"][-6:])
    for key in ("floors", "occupancy", "common", "peak"):
        if key in snap:
            data[key] = snap[key]
    prompt = (
        "Write the executive summary for this month's energy report, using only the data below.\n"
        "Structure (Markdown): a 2-3 sentence headline paragraph; '### What drove consumption' (3-4 bullets); "
        "'### Issues to fix' (most serious first); '### Top actions' (numbered, each with the saving in "
        f"{currency} per month and payback); '### Outlook' (forecast and budget). Under 350 words. "
        "Explain each point with the specific numbers.\n\n<data>\n"
        + json.dumps(data, default=str) + "\n</data>")
    try:
        response = _create(_client(), system=_system(site, currency),
                           messages=[{"role": "user", "content": prompt}])
        if response.stop_reason == "refusal" or not _text(response):
            return offline_summary(snap, currency), "offline"
        return _text(response), "ai"
    except anthropic.APIError as exc:
        log.warning("AI report failed: %s", exc)
        return offline_summary(snap, currency), "offline"


# ---------------------------------------------------------------------------- offline analyst
def _money(v, currency):
    return f"{currency}{v:,.0f}"


def offline_answer(site, snap, question, currency="₹"):
    """Keyword-routed answers built from the same engine output (no LLM)."""
    q = question.lower()
    parts, tools = [], []

    def has(*words):
        return any(w in q for w in words)

    if has("what if", "what-if", "simulate", "if i ", "if we "):
        tools.append("run_what_if")
        top = next((d for d in snap["devices"] if d["hours"] > 2), None)
        if top:
            r = engine.what_if(site, [{"device_id": top["id"], "hours": max(top["hours"] - 2, 0)}])
            parts.append(f"**What if {top['name']} ran 2 hours less per day?**\n\n"
                         f"- Units: {r['units_before']:.0f} → **{r['units_after']:.0f} kWh**\n"
                         f"- Bill: {_money(r['bill_before'], currency)} → **{_money(r['bill_after'], currency)}**\n"
                         f"- Saving: **{_money(r['monthly_saving'], currency)}/month**, "
                         f"{_money(r['yearly_saving'], currency)}/year\n\n"
                         "Use the What-If Simulator page to try any combination of changes.")
    if has("predict", "forecast", "next month", "future", "budget", "expect"):
        tools.append("get_forecast")
        fc = snap["forecast"]
        if fc["ok"]:
            p = fc["points"][0]
            text = (f"**Forecast for {p['month']}: {p['units']:.0f} kWh** (likely {p['low']:.0f}–{p['high']:.0f}), "
                    f"bill about **{_money(p['bill'], currency)}**. Usage is {fc['direction']} "
                    f"({fc['trend_percent']:+.1f}% per month, {fc['method']}).")
            if snap["budget_status"]:
                b = snap["budget_status"]
                text += (f"\n\nThat is **{_money(b['difference'], currency)} {'over' if b['over'] else 'under'}** your "
                         f"budget of {_money(b['budget'], currency)}. To stay within it, keep usage under "
                         f"**{b['max_units']:.0f} kWh**.")
            parts.append(text)
        else:
            parts.append(fc["reason"])
    if has("compare", "last month", "previous", "increase", "decrease", "change", "trend", "history"):
        tools.append("get_history")
        s = snap["series"]
        if len(s) >= 2:
            a, b = s[-2], s[-1]
            parts.append(f"**{b['month']} vs {a['month']}:** {b['units']:.0f} kWh vs {a['units']:.0f} kWh "
                         f"(**{b['change']:+.1f}%**), bill {_money(b['bill'], currency)} vs {_money(a['bill'], currency)}.")
    if has("anomal", "unusual", "waste", "wastage", "problem", "issue", "abnormal", "spike", "leak"):
        tools.append("get_anomalies")
        if snap["anomalies"]:
            parts.append("**Unusual patterns found:**\n" + "\n".join(
                f"- **{a['title']}** — {a['detail']}" for a in snap["anomalies"][:6]))
        else:
            parts.append("No unusual consumption patterns were detected. 👍")
    if has("peak", "demand", "load"):
        tools.append("get_peak_demand")
        p = engine.peak_analysis(site)
        if p.get("peak_kw"):
            text = f"**Peak demand: {p['peak_kw']:.0f} kW**"
            if p.get("peak_at"):
                text += f" at {p['peak_at']}; load factor {p['load_factor']:.0f}%"
            if p.get("utilisation"):
                text += f"; {p['utilisation']:.0f}% of contract demand"
            parts.append(text + ".")
    if has("save", "saving", "reduce", "tip", "recommend", "suggest", "lower", "cut"):
        tools.append("get_recommendations")
        recs = snap["recommendations"][:5]
        if recs:
            parts.append("**Top savings actions:**\n" + "\n".join(
                f"{i}. **{r['title']}** — saves {r['kwh_saved']:.0f} kWh ≈ **{_money(r['money_saved'], currency)}/month**"
                + (f", payback {r['payback_months']:.0f} months" if r["payback_months"] else ", no cost")
                for i, r in enumerate(recs, 1)))
    if has("room", "floor", "area", "line", "common") and snap.get("areas"):
        tools.append("get_breakdown")
        if "floor" in q and snap.get("floors"):
            parts.append("**Consumption by floor:**\n" + "\n".join(
                f"- **{f['label']}** — {f['kwh']:.0f} kWh"
                + (f" ({f['per_room']:.0f} kWh per room)" if f["per_room"] else "")
                + (f", common areas {f['common_kwh']:.0f} kWh" if f["common_kwh"] else "")
                for f in snap["floors"]))
        else:
            top = sorted(snap["areas"], key=lambda a: -a["kwh"])[:6]
            parts.append("**Highest-consuming areas:**\n" + "\n".join(
                f"- **{a['name']}** ({a['kind']}{', vacant' if a['kind'] == 'room' and not a['occupied'] else ''}) "
                f"— {a['kwh']:.0f} kWh" for a in top))
    if has("why", "high", "cause", "most", "top", "biggest", "consum", "where"):
        tools.append("get_breakdown")
        top = snap["devices"][:4]
        if top:
            parts.append("**Biggest consumers:**\n" + "\n".join(
                f"- {d['icon']} **{d['name']}** — {d['kwh']:.0f} kWh ({d['share']:.0f}%), "
                f"≈ {_money(d['cost'], currency)}/month" for d in top))
    if has("score", "efficien", "grade", "rating"):
        tools.append("get_overview")
        sc = snap["score"]
        parts.append(f"**Efficiency score: {sc['score']}/100 (grade {sc['grade']})**\n" + "\n".join(
            f"- {r['points']:+d}: {r['reason']}" for r in sc["reasons"]))

    if not parts:
        tools.append("get_overview")
        parts.append(offline_summary(snap, currency))
    return {"answer": "\n\n".join(parts), "tools": tools}


def offline_summary(snap, currency="₹"):
    lines = []
    month = snap["latest_month"] or "this month"
    change = f" ({snap['change']:+.1f}% vs previous month)" if snap["change"] is not None else ""
    lines.append(f"**{snap['site']['name']}** used **{snap['units']:.0f} kWh** in {month}{change}, "
                 f"a bill of **{_money(snap['bill']['total'], currency)}**. "
                 f"Efficiency score **{snap['score']['score']}/100 (grade {snap['score']['grade']})**.")
    if snap["devices"]:
        top = snap["devices"][0]
        lines.append(f"### What drove consumption\n- {top['name']} is the largest consumer at {top['kwh']:.0f} kWh "
                     f"({top['share']:.0f}%).\n" + "\n".join(
                         f"- {c['label']}: {c['kwh']:.0f} kWh ({c['share']:.0f}%)" for c in snap["categories"][:3]))
    if snap["anomalies"]:
        lines.append("### Issues to fix\n" + "\n".join(f"- **{a['title']}** — {a['detail']}"
                                                         for a in snap["anomalies"][:4]))
    if snap["recommendations"]:
        lines.append("### Top actions\n" + "\n".join(
            f"{i}. {r['title']} — {_money(r['money_saved'], currency)}/month"
            + (f", payback {r['payback_months']:.0f} months" if r["payback_months"] else "")
            for i, r in enumerate(snap["recommendations"][:4], 1)))
    fc = snap["forecast"]
    if fc["ok"]:
        p = fc["points"][0]
        lines.append(f"### Outlook\nNext month is forecast at {p['units']:.0f} kWh "
                     f"(≈ {_money(p['bill'], currency)}); usage is {fc['direction']}.")
    return "\n\n".join(lines)
