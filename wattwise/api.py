"""JSON endpoints used by the assistant, what-if simulator and report pages."""

import json

from flask import Blueprint, g, jsonify, request

from . import ai, engine
from .auth import login_required
from .db import execute, get_db, rows
from .views import owned_site

bp = Blueprint("api", __name__, url_prefix="/api")


def _currency():
    return g.user.get("currency") or "₹"


@bp.route("/sites/<int:site_id>/chat", methods=["POST"])
@login_required
def chat(site_id):
    site = owned_site(site_id)
    question = (request.get_json(silent=True) or {}).get("message", "").strip()
    if not question:
        return jsonify(error="Type a question first."), 400
    if len(question) > 2000:
        return jsonify(error="Please keep questions under 2000 characters."), 400
    history = rows("SELECT role, content FROM chat_messages WHERE site_id = ? ORDER BY id DESC LIMIT 12",
                   (site_id,))[::-1]
    result = ai.chat(site, engine.snapshot(site), history, question, _currency())
    db = get_db()
    db.execute("INSERT INTO chat_messages (site_id, role, content) VALUES (?, 'user', ?)", (site_id, question))
    db.execute("INSERT INTO chat_messages (site_id, role, content, tools_used) VALUES (?, 'assistant', ?, ?)",
               (site_id, result["answer"], json.dumps(sorted(set(result["tools"])))))
    db.commit()
    return jsonify(answer=result["answer"], tools=sorted(set(result["tools"])), mode=result["mode"],
                   note=result.get("note"))


@bp.route("/sites/<int:site_id>/chat/clear", methods=["POST"])
@login_required
def clear_chat(site_id):
    owned_site(site_id)
    execute("DELETE FROM chat_messages WHERE site_id = ?", (site_id,))
    return jsonify(ok=True)


@bp.route("/sites/<int:site_id>/what-if", methods=["POST"])
@login_required
def what_if(site_id):
    site = owned_site(site_id)
    data = request.get_json(silent=True) or {}
    ids = {d["id"] for d in site["devices"]}
    changes = []
    for c in data.get("changes", []):
        try:
            if int(c.get("device_id")) not in ids:
                continue
            changes.append({"device_id": int(c["device_id"]),
                            "hours": None if c.get("hours") is None else max(0.0, min(float(c["hours"]), 24.0)),
                            "watts": None if c.get("watts") is None else max(1.0, float(c["watts"])),
                            "quantity": None if c.get("quantity") is None else max(0, int(c["quantity"]))})
        except (TypeError, ValueError):
            return jsonify(error="Invalid change values."), 400
    try:
        ac_up = max(0.0, min(float(data.get("ac_setpoint_up") or 0), 6.0))
        shave = max(0.0, min(float(data.get("peak_shave_percent") or 0), 50.0))
    except (TypeError, ValueError):
        return jsonify(error="Invalid values."), 400
    return jsonify(engine.what_if(site, changes, ac_setpoint_up=ac_up, peak_shave_percent=shave))


@bp.route("/sites/<int:site_id>/report-summary", methods=["POST"])
@login_required
def report_summary(site_id):
    site = owned_site(site_id)
    text, mode = ai.ai_report_summary(site, engine.snapshot(site), _currency())
    return jsonify(summary=text, mode=mode)
