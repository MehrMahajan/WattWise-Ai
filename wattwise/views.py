"""Page routes and form handlers."""

import csv
import io
import json
import re
from datetime import datetime

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import engine
from .auth import login_required
from .db import execute, get_db, load_site, one, rows

bp = Blueprint("views", __name__)

SECTORS = {
    "home": {"label": "Home", "icon": "🏠", "tagline": "Appliances, bills and family habits",
             "occupants_label": "People living here", "area_kinds": ["room", "zone"]},
    "hospitality": {"label": "Hospitality", "icon": "🏨", "tagline": "Hotels and resorts — rooms, floors and guests",
                    "occupants_label": "Number of guest rooms", "area_kinds": ["room", "floor", "common", "zone"]},
    "hostel": {"label": "Hostels", "icon": "🏫", "tagline": "College hostels and PGs — floors, rooms, common areas",
               "occupants_label": "Number of residents", "area_kinds": ["room", "common", "zone"]},
    "industry": {"label": "Industries", "icon": "🏭", "tagline": "Factories — machines, production and peak demand",
                 "occupants_label": "Workers (optional)", "area_kinds": ["line", "zone", "common"]},
}
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


# ---------------------------------------------------------------------------- helpers
def owned_site(site_id):
    """Load a site the current user owns, or 404 (never reveal other users' sites)."""
    site = one("SELECT user_id FROM sites WHERE id = ?", (site_id,))
    if not site or site["user_id"] != g.user["id"]:
        abort(404)
    return load_site(site_id)


def user_sites():
    return rows("SELECT * FROM sites WHERE user_id = ? ORDER BY created_at", (g.user["id"],))


def num(name, default=None, minimum=None, maximum=None, integer=False):
    raw = (request.form.get(name) or "").strip()
    if raw == "":
        return default
    try:
        value = int(raw) if integer else float(raw)
    except ValueError:
        raise ValueError(f"{name.replace('_', ' ').capitalize()} must be a number.")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name.replace('_', ' ').capitalize()} must be at least {minimum}.")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name.replace('_', ' ').capitalize()} must be at most {maximum}.")
    return value


def back_to(endpoint, site_id, anchor=""):
    return redirect(url_for(endpoint, site_id=site_id) + anchor)


@bp.app_context_processor
def inject_nav():
    if not g.get("user"):
        return {"SECTORS": SECTORS}
    return {"SECTORS": SECTORS, "nav_sites": user_sites()}


# ---------------------------------------------------------------------------- public
@bp.route("/")
def landing():
    return render_template("landing.html", public_page=True)


# ---------------------------------------------------------------------------- dashboard
@bp.route("/dashboard")
@login_required
def dashboard():
    sites = user_sites()
    if not sites:
        return redirect(url_for("views.new_site"))
    cards = []
    for s in sites:
        snap = engine.snapshot(load_site(s["id"]))
        cards.append(snap)
    totals = {
        "units": sum(c["units"] for c in cards),
        "bill": sum(c["bill"]["total"] for c in cards),
        "issues": sum(len(c["anomalies"]) for c in cards),
        "savings": sum(c["savings_potential"] for c in cards),
        "co2": sum(c["co2_kg"] for c in cards),
    }
    high_alerts = [dict(a, site=c["site"]) for c in cards for a in c["anomalies"] if a["severity"] == "high"][:6]
    return render_template("dashboard.html", cards=cards, totals=totals, high_alerts=high_alerts)


@bp.route("/sector/<sector>")
@login_required
def sector(sector):
    if sector not in SECTORS:
        abort(404)
    sites = [s for s in user_sites() if s["sector"] == sector]
    if len(sites) == 1:
        return redirect(url_for("views.site", site_id=sites[0]["id"]))
    snaps = [engine.snapshot(load_site(s["id"])) for s in sites]
    return render_template("sector.html", sector=sector, info=SECTORS[sector], snaps=snaps)


@bp.route("/sites/new", methods=["GET", "POST"])
@login_required
def new_site():
    sector = request.values.get("sector", "home")
    if sector not in SECTORS:
        sector = "home"
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        try:
            occupants = num("occupants", minimum=0, integer=True)
            budget = num("budget", minimum=0)
            contract = num("contract_kw", minimum=0)
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template("site_new.html", sector=sector)
        if not name:
            flash("Give your site a name.", "error")
            return render_template("site_new.html", sector=sector)
        site_id = execute(
            "INSERT INTO sites (user_id, name, sector, city, occupants, budget, contract_kw, tariff_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (g.user["id"], name, sector, request.form.get("city", "").strip() or None, occupants, budget,
             contract, json.dumps(engine.DEFAULT_TARIFFS[sector])))
        flash(f"{name} created. Add equipment and your first meter reading to unlock insights.", "success")
        return redirect(url_for("views.equipment", site_id=site_id))
    return render_template("site_new.html", sector=sector)


@bp.route("/sites/<int:site_id>")
@login_required
def site(site_id):
    s = owned_site(site_id)
    snap = engine.snapshot(s)
    return render_template("site.html", s=s, snap=snap, info=SECTORS[s["sector"]], active="overview")


# ---------------------------------------------------------------------------- equipment & areas
@bp.route("/sites/<int:site_id>/equipment")
@login_required
def equipment(site_id):
    s = owned_site(site_id)
    snap = engine.snapshot(s)
    cats = engine.SECTOR_DEFAULT_CATEGORIES[s["sector"]]
    all_cats = [(k, v["label"]) for k, v in engine.CATEGORIES.items()]
    return render_template("equipment.html", s=s, snap=snap, info=SECTORS[s["sector"]], active="equipment",
                           categories=all_cats, labels=dict(all_cats), suggested=cats)


@bp.route("/sites/<int:site_id>/devices", methods=["POST"])
@login_required
def add_device(site_id):
    s = owned_site(site_id)
    name = request.form.get("name", "").strip()
    try:
        watts = num("watts", minimum=1)
        hours = num("hours", minimum=0, maximum=24)
        qty = num("quantity", default=1, minimum=1, integer=True)
        star = num("star", minimum=1, maximum=5, integer=True)
        if not name or watts is None or hours is None:
            raise ValueError("Name, watts and hours per day are required.")
    except ValueError as exc:
        flash(str(exc), "error")
        return back_to("views.equipment", site_id)
    category = request.form.get("category") or "auto"
    if category == "auto" or category not in engine.CATEGORIES:
        category = engine.detect_category(name)
    area_id = request.form.get("area_id", type=int)
    if area_id and not any(a["id"] == area_id for a in s["areas"]):
        area_id = None
    execute("INSERT INTO devices (site_id, area_id, name, category, watts, quantity, hours, star) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (site_id, area_id, name, category, watts, qty, hours, star))
    flash(f"Added {name} ({engine.CATEGORIES[category]['label']}).", "success")
    return back_to("views.equipment", site_id, "#devices")


@bp.route("/sites/<int:site_id>/devices/<int:device_id>/update", methods=["POST"])
@login_required
def update_device(site_id, device_id):
    owned_site(site_id)
    try:
        hours = num("hours", minimum=0, maximum=24)
        qty = num("quantity", minimum=1, integer=True)
        watts = num("watts", minimum=1)
    except ValueError as exc:
        flash(str(exc), "error")
        return back_to("views.equipment", site_id, "#devices")
    execute("UPDATE devices SET hours = COALESCE(?, hours), quantity = COALESCE(?, quantity), "
            "watts = COALESCE(?, watts) WHERE id = ? AND site_id = ?", (hours, qty, watts, device_id, site_id))
    flash("Device updated.", "success")
    return back_to("views.equipment", site_id, "#devices")


@bp.route("/sites/<int:site_id>/devices/<int:device_id>/delete", methods=["POST"])
@login_required
def delete_device(site_id, device_id):
    owned_site(site_id)
    execute("DELETE FROM devices WHERE id = ? AND site_id = ?", (device_id, site_id))
    flash("Device removed.", "success")
    return back_to("views.equipment", site_id, "#devices")


@bp.route("/sites/<int:site_id>/areas", methods=["POST"])
@login_required
def add_area(site_id):
    owned_site(site_id)
    name = request.form.get("name", "").strip()
    kind = request.form.get("kind", "room")
    try:
        floor = num("floor", integer=True, minimum=0, maximum=200)
        count = num("count", default=1, integer=True, minimum=1, maximum=200)
    except ValueError as exc:
        flash(str(exc), "error")
        return back_to("views.equipment", site_id, "#areas")
    if not name or kind not in ("room", "floor", "common", "line", "zone"):
        flash("Enter a name and type for the area.", "error")
        return back_to("views.equipment", site_id, "#areas")
    occupied = 1 if request.form.get("occupied", "1") == "1" else 0
    db = get_db()
    if count == 1:
        db.execute("INSERT INTO areas (site_id, name, kind, floor, occupied) VALUES (?, ?, ?, ?, ?)",
                   (site_id, name, kind, floor, occupied))
    else:  # bulk add: "Room" x 10 on floor 2 -> Room 201..210
        start = (floor or 0) * 100 + 1
        for i in range(count):
            db.execute("INSERT INTO areas (site_id, name, kind, floor, occupied) VALUES (?, ?, ?, ?, ?)",
                       (site_id, f"{name} {start + i}", kind, floor, occupied))
    db.commit()
    flash(f"Added {count} area(s).", "success")
    return back_to("views.equipment", site_id, "#areas")


@bp.route("/sites/<int:site_id>/areas/<int:area_id>/toggle", methods=["POST"])
@login_required
def toggle_area(site_id, area_id):
    owned_site(site_id)
    execute("UPDATE areas SET occupied = 1 - occupied WHERE id = ? AND site_id = ?", (area_id, site_id))
    return back_to("views.equipment", site_id, "#areas")


@bp.route("/sites/<int:site_id>/areas/<int:area_id>/delete", methods=["POST"])
@login_required
def delete_area(site_id, area_id):
    owned_site(site_id)
    execute("DELETE FROM areas WHERE id = ? AND site_id = ?", (area_id, site_id))
    flash("Area removed (its equipment was kept, unassigned).", "success")
    return back_to("views.equipment", site_id, "#areas")


# ---------------------------------------------------------------------------- readings
@bp.route("/sites/<int:site_id>/readings")
@login_required
def readings(site_id):
    s = owned_site(site_id)
    snap = engine.snapshot(s)
    return render_template("readings.html", s=s, snap=snap, info=SECTORS[s["sector"]], active="readings",
                           this_month=datetime.now().strftime("%Y-%m"))


@bp.route("/sites/<int:site_id>/readings", methods=["POST"])
@login_required
def add_reading(site_id):
    owned_site(site_id)
    month = request.form.get("month", "").strip()
    try:
        if not MONTH_RE.match(month):
            raise ValueError("Month must look like 2026-11.")
        units = num("units", minimum=0)
        prev, curr = num("previous", minimum=0), num("current", minimum=0)
        if units is None and prev is not None and curr is not None:
            if curr < prev:
                raise ValueError("Current meter reading can't be lower than the previous one.")
            units = curr - prev
        if units is None:
            raise ValueError("Enter units used, or previous and current meter readings.")
        production = num("production", minimum=0)
        occupancy = num("occupancy", minimum=0, maximum=100)
        peak = num("peak_kw", minimum=0)
    except ValueError as exc:
        flash(str(exc), "error")
        return back_to("views.readings", site_id)
    execute("INSERT INTO readings (site_id, month, units, production, occupancy, peak_kw) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (site_id, month) DO UPDATE SET units = excluded.units, production = excluded.production, "
            "occupancy = excluded.occupancy, peak_kw = excluded.peak_kw",
            (site_id, month, units, production, occupancy, peak))
    flash(f"Saved {units:,.0f} kWh for {month}.", "success")
    return back_to("views.readings", site_id)


@bp.route("/sites/<int:site_id>/readings/<int:reading_id>/delete", methods=["POST"])
@login_required
def delete_reading(site_id, reading_id):
    owned_site(site_id)
    execute("DELETE FROM readings WHERE id = ? AND site_id = ?", (reading_id, site_id))
    flash("Reading deleted.", "success")
    return back_to("views.readings", site_id)


@bp.route("/sites/<int:site_id>/sub-readings", methods=["POST"])
@login_required
def add_sub_reading(site_id):
    s = owned_site(site_id)
    month = request.form.get("month", "").strip()
    target = request.form.get("target", "")
    try:
        if not MONTH_RE.match(month):
            raise ValueError("Month must look like 2026-11.")
        units = num("units", minimum=0)
        if units is None:
            raise ValueError("Enter the units used.")
        kind, _, ident = target.partition(":")
        ident = int(ident)
    except ValueError as exc:
        flash(str(exc) if "invalid literal" not in str(exc) else "Choose a room, area or machine.", "error")
        return back_to("views.readings", site_id, "#sub")
    area_id = ident if kind == "area" and any(a["id"] == ident for a in s["areas"]) else None
    device_id = ident if kind == "device" and any(d["id"] == ident for d in s["devices"]) else None
    if not (area_id or device_id):
        flash("Choose a room, area or machine.", "error")
        return back_to("views.readings", site_id, "#sub")
    db = get_db()
    db.execute("DELETE FROM area_readings WHERE site_id = ? AND month = ? AND area_id IS ? AND device_id IS ?",
               (site_id, month, area_id, device_id))
    db.execute("INSERT INTO area_readings (site_id, area_id, device_id, month, units) VALUES (?, ?, ?, ?, ?)",
               (site_id, area_id, device_id, month, units))
    db.commit()
    flash("Sub-meter reading saved.", "success")
    return back_to("views.readings", site_id, "#sub")


@bp.route("/sites/<int:site_id>/import", methods=["POST"])
@login_required
def import_csv(site_id):
    """CSV import. Monthly: month,units[,production,occupancy,peak_kw]. Load profile: timestamp,kw."""
    owned_site(site_id)
    kind = request.form.get("kind")
    upload = request.files.get("file")
    if not upload or not upload.filename.lower().endswith(".csv"):
        flash("Choose a .csv file.", "error")
        return back_to("views.readings", site_id, "#import")
    try:
        text = upload.read().decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        fields = [f.strip().lower() for f in reader.fieldnames or []]
        reader.fieldnames = fields
        db = get_db()
        added, skipped = 0, 0
        if kind == "monthly":
            if not {"month", "units"} <= set(fields):
                raise ValueError("The CSV needs 'month' and 'units' columns.")
            for row in reader:
                try:
                    month, units = row["month"].strip(), float(row["units"])
                    if not MONTH_RE.match(month) or units < 0:
                        raise ValueError
                    extra = [float(row[k]) if row.get(k) not in (None, "") else None
                             for k in ("production", "occupancy", "peak_kw")]
                except (ValueError, TypeError, AttributeError):
                    skipped += 1
                    continue
                db.execute("INSERT INTO readings (site_id, month, units, production, occupancy, peak_kw) "
                           "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (site_id, month) DO UPDATE SET "
                           "units = excluded.units, production = excluded.production, "
                           "occupancy = excluded.occupancy, peak_kw = excluded.peak_kw",
                           (site_id, month, units, *extra))
                added += 1
        elif kind == "profile":
            if not {"timestamp", "kw"} <= set(fields):
                raise ValueError("The CSV needs 'timestamp' and 'kw' columns.")
            db.execute("DELETE FROM load_profile WHERE site_id = ?", (site_id,))
            for row in reader:
                try:
                    ts = datetime.fromisoformat(row["timestamp"].strip()).strftime("%Y-%m-%d %H:%M")
                    kw = float(row["kw"])
                    if kw < 0:
                        raise ValueError
                except (ValueError, TypeError, AttributeError):
                    skipped += 1
                    continue
                db.execute("INSERT INTO load_profile (site_id, ts, kw) VALUES (?, ?, ?)", (site_id, ts, kw))
                added += 1
        else:
            raise ValueError("Unknown import type.")
        db.commit()
        flash(f"Imported {added} row(s)" + (f", skipped {skipped} invalid row(s)." if skipped else "."),
              "success" if added else "error")
    except (UnicodeDecodeError, csv.Error, ValueError) as exc:
        flash(f"Could not import: {exc}", "error")
    return back_to("views.readings", site_id, "#import")


# ---------------------------------------------------------------------------- AI, what-if, report
@bp.route("/sites/<int:site_id>/assistant")
@login_required
def assistant(site_id):
    s = owned_site(site_id)
    history = rows("SELECT role, content, tools_used FROM chat_messages WHERE site_id = ? ORDER BY id", (site_id,))
    for h in history:
        h["tools"] = json.loads(h.pop("tools_used") or "[]")
    return render_template("assistant.html", s=s, info=SECTORS[s["sector"]], active="assistant", history=history)


@bp.route("/assistant")
@login_required
def assistant_home():
    sites = user_sites()
    if not sites:
        return redirect(url_for("views.new_site"))
    return redirect(url_for("views.assistant", site_id=sites[0]["id"]))


@bp.route("/sites/<int:site_id>/what-if")
@login_required
def whatif(site_id):
    s = owned_site(site_id)
    snap = engine.snapshot(s)
    return render_template("whatif.html", s=s, snap=snap, info=SECTORS[s["sector"]], active="whatif")


@bp.route("/sites/<int:site_id>/report")
@login_required
def report(site_id):
    s = owned_site(site_id)
    snap = engine.snapshot(s)
    return render_template("report.html", s=s, snap=snap, info=SECTORS[s["sector"]], active="report",
                           generated=datetime.now().strftime("%d %b %Y, %H:%M"))


@bp.route("/reports")
@login_required
def reports_home():
    sites = user_sites()
    if not sites:
        return redirect(url_for("views.new_site"))
    snaps = [engine.snapshot(load_site(s["id"])) for s in sites]
    return render_template("reports.html", snaps=snaps)


# ---------------------------------------------------------------------------- settings
@bp.route("/sites/<int:site_id>/settings", methods=["GET", "POST"])
@login_required
def site_settings(site_id):
    s = owned_site(site_id)
    if request.method == "POST":
        try:
            name = request.form.get("name", "").strip()
            if not name:
                raise ValueError("Name cannot be empty.")
            limits = request.form.getlist("slab_limit")
            rates = request.form.getlist("slab_rate")
            slabs = []
            for limit, rate in zip(limits, rates):
                if not rate.strip():
                    continue
                slabs.append([float(limit) if limit.strip() else None, float(rate)])
            tariff = {"slabs": slabs,
                      "fixed_charge": num("fixed_charge", default=0, minimum=0),
                      "demand_charge": num("demand_charge", default=0, minimum=0),
                      "tax_percent": num("tax_percent", default=0, minimum=0, maximum=100)}
            problems = engine.validate_tariff(tariff)
            if problems:
                raise ValueError(" ".join(problems))
            execute("UPDATE sites SET name = ?, city = ?, occupants = ?, budget = ?, contract_kw = ?, tariff_json = ? "
                    "WHERE id = ?",
                    (name, request.form.get("city", "").strip() or None,
                     num("occupants", minimum=0, integer=True), num("budget", minimum=0),
                     num("contract_kw", minimum=0), json.dumps(tariff), site_id))
            flash("Settings saved.", "success")
            return back_to("views.site_settings", site_id)
        except ValueError as exc:
            msg = str(exc)
            flash(msg if "could not convert" not in msg else "Tariff rates and limits must be numbers.", "error")
            s = owned_site(site_id)
    return render_template("site_settings.html", s=s, info=SECTORS[s["sector"]], active="settings")


@bp.route("/sites/<int:site_id>/delete", methods=["POST"])
@login_required
def delete_site(site_id):
    s = owned_site(site_id)
    if request.form.get("confirm_name", "").strip() != s["name"]:
        flash("Type the site name exactly to confirm deletion.", "error")
        return back_to("views.site_settings", site_id)
    execute("DELETE FROM sites WHERE id = ?", (site_id,))
    flash(f"Deleted {s['name']} and all its data.", "success")
    return redirect(url_for("views.dashboard"))


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "profile":
            name = request.form.get("name", "").strip()
            currency = request.form.get("currency", "₹").strip()[:4] or "₹"
            if len(name) < 2:
                flash("Please enter your name.", "error")
            else:
                execute("UPDATE users SET name = ?, currency = ? WHERE id = ?", (name, currency, g.user["id"]))
                flash("Profile updated.", "success")
        elif action == "password":
            user = one("SELECT password_hash FROM users WHERE id = ?", (g.user["id"],))
            new = request.form.get("new_password", "")
            if not check_password_hash(user["password_hash"], request.form.get("current_password", "")):
                flash("Current password is incorrect.", "error")
            elif len(new) < 8:
                flash("New password must be at least 8 characters.", "error")
            else:
                execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), g.user["id"]))
                flash("Password changed.", "success")
        return redirect(url_for("views.profile"))
    stats = one("SELECT COUNT(*) AS sites FROM sites WHERE user_id = ?", (g.user["id"],))
    return render_template("profile.html", stats=stats)
