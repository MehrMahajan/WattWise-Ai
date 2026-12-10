"""Consumption analytics: breakdowns, intensity, peak demand, anomaly detection and score.

Every function takes a `site` dict as returned by `db.load_site` and returns plain data.
"""

from collections import defaultdict
from statistics import mean, median

from .categories import category_info, max_hours
from .tariff import bill_total

DAYS_IN_MONTH = 30

SECTOR_LABELS = {"home": "Home", "hospitality": "Hospitality", "hostel": "Hostel", "industry": "Industry"}

# Typical monthly intensity, used to judge whether a site is efficient for its type.
BENCHMARKS = {
    "home": {"label": "kWh per person", "good": 70, "typical": 100},
    "hostel": {"label": "kWh per resident", "good": 50, "typical": 75},
    "hospitality": {"label": "kWh per occupied room", "good": 900, "typical": 1400},
    "industry": {"label": "kWh per unit produced", "good": None, "typical": None},
}

SPIKE_PERCENT = 20          # month above the recent average by this much = spike
SHARE_ALERT_PERCENT = 40    # one device using more than this share (with 4+ devices)
PEER_OUTLIER_RATIO = 1.5    # area using 1.5x the median of similar areas
UNACCOUNTED_PERCENT = 25    # meter units not explained by the device list


# ---------------------------------------------------------------------------- basics
def device_kwh(d):
    """Estimated monthly kWh = watts x hours/day x 30 days x quantity / 1000."""
    return d["watts"] * d["hours"] * DAYS_IN_MONTH * d["quantity"] / 1000


def latest_month(site):
    return site["readings"][-1]["month"] if site["readings"] else None


def estimated_units(site):
    return sum(device_kwh(d) for d in site["devices"])


def current_units(site):
    """Best figure for this month's consumption: latest meter reading, else device estimate."""
    if site["readings"]:
        return site["readings"][-1]["units"]
    return estimated_units(site)


def current_peak(site):
    peaks = [r["peak_kw"] for r in site["readings"] if r.get("peak_kw")]
    if peaks:
        return peaks[-1]
    if site["load_profile"]:
        return max(p["kw"] for p in site["load_profile"])
    return None


def average_rate(site):
    """Average cost per kWh at the current consumption level (includes fixed charges and tax)."""
    units = current_units(site)
    if units <= 0:
        slabs = site["tariff"]["slabs"]
        return slabs[0][1]
    return bill_total(units, site["tariff"], current_peak(site)) / units


def _metered_by(site, key):
    """Latest-month sub-meter readings keyed by area_id or device_id."""
    readings = [r for r in site["area_readings"] if r.get(key)]
    if not readings:
        return {}, None
    month = max(r["month"] for r in readings)
    totals = defaultdict(float)
    for r in readings:
        if r["month"] == month:
            totals[r[key]] += r["units"]
    return dict(totals), month


# ---------------------------------------------------------------------------- breakdowns
def device_breakdown(site):
    metered, _ = _metered_by(site, "device_id")
    rate = average_rate(site)
    items = []
    for d in site["devices"]:
        kwh = metered.get(d["id"], device_kwh(d))
        items.append({
            "id": d["id"], "name": d["name"], "category": d["category"],
            "category_label": category_info(d["category"])["label"],
            "icon": category_info(d["category"])["icon"],
            "area": d.get("area_name"), "watts": d["watts"], "hours": d["hours"],
            "quantity": d["quantity"], "star": d.get("star"),
            "kwh": round(kwh, 1), "cost": round(kwh * rate, 0),
            "source": "metered" if d["id"] in metered else "estimated",
        })
    total = sum(i["kwh"] for i in items) or 1
    for i in items:
        i["share"] = round(i["kwh"] / total * 100, 1)
    return sorted(items, key=lambda i: i["kwh"], reverse=True)


def category_breakdown(site):
    totals = defaultdict(float)
    for item in device_breakdown(site):
        totals[item["category"]] += item["kwh"]
    total = sum(totals.values()) or 1
    return sorted(
        [{"category": k, "label": category_info(k)["label"], "icon": category_info(k)["icon"],
          "kwh": round(v, 1), "share": round(v / total * 100, 1)} for k, v in totals.items()],
        key=lambda c: c["kwh"], reverse=True)


def area_breakdown(site):
    """kWh per area for the latest month: sub-meter reading if present, else device estimate."""
    metered, month = _metered_by(site, "area_id")
    estimate = defaultdict(float)
    for d in site["devices"]:
        if d.get("area_id"):
            estimate[d["area_id"]] += device_kwh(d)
    result = []
    for a in site["areas"]:
        kwh = metered.get(a["id"], estimate.get(a["id"], 0.0))
        result.append({**{k: a[k] for k in ("id", "name", "kind", "floor", "occupied")},
                       "kwh": round(kwh, 1),
                       "source": "metered" if a["id"] in metered else "estimated"})
    return result, month


def floor_breakdown(site):
    areas, _ = area_breakdown(site)
    floors = defaultdict(lambda: {"kwh": 0.0, "rooms": 0, "common_kwh": 0.0})
    for a in areas:
        if a["floor"] is None:
            continue
        f = floors[a["floor"]]
        f["kwh"] += a["kwh"]
        if a["kind"] == "room":
            f["rooms"] += 1
        if a["kind"] == "common":
            f["common_kwh"] += a["kwh"]
    return [{"floor": k, "label": floor_label(k), "kwh": round(v["kwh"], 1), "rooms": v["rooms"],
             "common_kwh": round(v["common_kwh"], 1),
             "per_room": round((v["kwh"] - v["common_kwh"]) / v["rooms"], 1) if v["rooms"] else None}
            for k, v in sorted(floors.items())]


def floor_label(n):
    return "Ground floor" if n == 0 else f"Floor {n}"


def occupancy_split(site):
    """Average room consumption for occupied vs unoccupied rooms (hotels / hostels)."""
    areas, _ = area_breakdown(site)
    rooms = [a for a in areas if a["kind"] == "room"]
    occ = [a["kwh"] for a in rooms if a["occupied"]]
    vac = [a["kwh"] for a in rooms if not a["occupied"]]
    return {"occupied_rooms": len(occ), "vacant_rooms": len(vac),
            "occupied_avg": round(mean(occ), 1) if occ else 0,
            "vacant_avg": round(mean(vac), 1) if vac else 0,
            "vacant_total": round(sum(vac), 1)}


def common_vs_rooms(site):
    areas, _ = area_breakdown(site)
    common = sum(a["kwh"] for a in areas if a["kind"] == "common")
    rooms = sum(a["kwh"] for a in areas if a["kind"] == "room")
    total = common + rooms or 1
    return {"common_kwh": round(common, 1), "rooms_kwh": round(rooms, 1),
            "common_share": round(common / total * 100, 1)}


# ---------------------------------------------------------------------------- time series
def monthly_series(site):
    series = []
    tariff = site["tariff"]
    for i, r in enumerate(site["readings"]):
        prev = site["readings"][i - 1]["units"] if i else None
        series.append({
            "month": r["month"], "units": r["units"],
            "bill": bill_total(r["units"], tariff, r.get("peak_kw")),
            "change": round((r["units"] - prev) / prev * 100, 1) if prev else None,
            "production": r.get("production"), "occupancy": r.get("occupancy"), "peak_kw": r.get("peak_kw"),
            "intensity": _intensity_for(site, r),
        })
    return series


def _intensity_for(site, reading):
    sector, units = site["sector"], reading["units"]
    if sector == "industry":
        return round(units / reading["production"], 3) if reading.get("production") else None
    if sector == "hospitality":
        rooms = site.get("occupants") or 0
        occ = (reading.get("occupancy") or 100) / 100
        return round(units / (rooms * occ), 1) if rooms and occ else None
    people = site.get("occupants") or 0
    if sector == "hostel" and reading.get("occupancy"):
        people = people * reading["occupancy"] / 100
    return round(units / people, 1) if people else None


def intensity(site):
    """Latest intensity figure with its benchmark, e.g. kWh per person."""
    bench = BENCHMARKS[site["sector"]]
    value = _intensity_for(site, site["readings"][-1]) if site["readings"] else None
    status = None
    if value is not None and bench["good"]:
        status = "good" if value <= bench["good"] else "typical" if value <= bench["typical"] else "high"
    return {"value": value, "label": bench["label"], "good": bench["good"],
            "typical": bench["typical"], "status": status}


def trend_slope(values):
    """Least-squares slope through a list of numbers (units per step)."""
    n = len(values)
    if n < 2:
        return 0.0
    mx, my = (n - 1) / 2, sum(values) / n
    den = sum((x - mx) ** 2 for x in range(n))
    return sum((x - mx) * (y - my) for x, y in enumerate(values)) / den


# ---------------------------------------------------------------------------- peak demand
def peak_analysis(site):
    profile = site["load_profile"]
    contract = site.get("contract_kw")
    if not profile:
        peak = current_peak(site)
        return {"has_profile": False, "peak_kw": peak, "contract_kw": contract,
                "utilisation": round(peak / contract * 100, 1) if peak and contract else None}
    kws = [p["kw"] for p in profile]
    top = max(profile, key=lambda p: p["kw"])
    hourly = defaultdict(list)
    for p in profile:
        hourly[int(p["ts"][11:13])].append(p["kw"])
    hourly_avg = [round(mean(hourly[h]), 1) if hourly[h] else 0 for h in range(24)]
    night = [v for h, v in enumerate(hourly_avg) if h < 5 and v]
    day = [v for h, v in enumerate(hourly_avg) if 9 <= h < 18 and v]
    avg = mean(kws)
    return {
        "has_profile": True, "peak_kw": round(top["kw"], 1), "peak_at": top["ts"],
        "average_kw": round(avg, 1), "load_factor": round(avg / top["kw"] * 100, 1),
        "hourly": hourly_avg, "night_base_kw": round(mean(night), 1) if night else None,
        "day_avg_kw": round(mean(day), 1) if day else None, "contract_kw": contract,
        "utilisation": round(top["kw"] / contract * 100, 1) if contract else None,
        "days": sorted({p["ts"][:10] for p in profile}),
    }


# ---------------------------------------------------------------------------- anomalies
def _anomaly(severity, kind, title, detail, **extra):
    return {"severity": severity, "kind": kind, "title": title, "detail": detail, **extra}


def detect_anomalies(site):
    """Rule-based anomaly detection. Each finding explains the numbers behind it."""
    found = []
    sector = site["sector"]
    readings = site["readings"]

    # 1. Month-on-month spike against the recent average
    if len(readings) >= 2:
        latest = readings[-1]
        previous = [r["units"] for r in readings[-4:-1]]
        base = mean(previous)
        if base > 0:
            jump = (latest["units"] - base) / base * 100
            if jump > SPIKE_PERCENT:
                found.append(_anomaly(
                    "high" if jump > 40 else "medium", "spike",
                    f"Usage spike in {latest['month']}",
                    f"{latest['units']:.0f} kWh is {jump:.0f}% above the average of the previous "
                    f"{len(previous)} month(s) ({base:.0f} kWh).", value=round(jump, 1)))

    # 2. Devices running longer than is normal for their type
    for d in site["devices"]:
        info = category_info(d["category"])
        limit = max_hours(d["category"], sector)
        if not info["always_on"] and d["hours"] > limit:
            found.append(_anomaly(
                "medium", "hours", f"{d['name']} runs {d['hours']:g} h/day",
                f"Typical maximum for {info['label'].lower()} here is {limit} h/day. {info['tip']}",
                device=d["name"]))

    # 3. One device dominating the bill (only meaningful with several devices)
    breakdown = device_breakdown(site)
    if len(breakdown) >= 4 and breakdown[0]["share"] > SHARE_ALERT_PERCENT:
        top = breakdown[0]
        found.append(_anomaly(
            "low", "share", f"{top['name']} uses {top['share']:.0f}% of the total",
            "A single item dominating consumption is the first place to look for savings.",
            device=top["name"]))

    # 4. Meter shows much more than the equipment list explains
    if readings and site["devices"]:
        meter, est = readings[-1]["units"], estimated_units(site)
        if meter > 0 and (meter - est) / meter * 100 > UNACCOUNTED_PERCENT:
            found.append(_anomaly(
                "medium", "unaccounted", "Consumption not explained by your equipment list",
                f"The meter shows {meter:.0f} kWh but listed equipment explains about {est:.0f} kWh. "
                "Something is missing from the list, left running, or there is leakage / faulty wiring."))

    # 5. Rooms / floors / lines far above similar peers (robust: compared to the median)
    areas, _ = area_breakdown(site)
    by_kind = defaultdict(list)
    for a in areas:
        if a["kwh"] > 0:
            by_kind[(a["kind"], a["occupied"])].append(a)
    for (kind, occupied), group in by_kind.items():
        if len(group) < 4 or kind == "common":
            continue
        mid = median(a["kwh"] for a in group)
        for a in group:
            if mid > 0 and a["kwh"] > mid * PEER_OUTLIER_RATIO:
                found.append(_anomaly(
                    "high" if a["kwh"] > mid * 2 else "medium", "outlier",
                    f"{a['name']} uses {a['kwh'] / mid:.1f}× a typical {kind}",
                    f"{a['kwh']:.0f} kWh against a median of {mid:.0f} kWh for similar "
                    f"{'occupied ' if occupied and kind == 'room' else ''}{kind}s.", area=a["name"]))

    # 6. Vacant rooms still consuming (hotels / hostels)
    if sector in ("hospitality", "hostel"):
        occ = occupancy_split(site)
        if occ["vacant_rooms"] and occ["occupied_avg"] > 0 and occ["vacant_avg"] > occ["occupied_avg"] * 0.3:
            found.append(_anomaly(
                "high", "vacant", "Vacant rooms are using electricity",
                f"{occ['vacant_rooms']} vacant room(s) average {occ['vacant_avg']:.0f} kWh — "
                f"{occ['vacant_avg'] / occ['occupied_avg'] * 100:.0f}% of an occupied room. "
                "ACs, lights or heaters are probably being left on."))

    # 7. Industry: energy per unit produced getting worse, demand near contract, idle night load
    if sector == "industry":
        sec = [(r["month"], r["units"] / r["production"]) for r in readings if r.get("production")]
        if len(sec) >= 3:
            base = mean(v for _, v in sec[-4:-1])
            month, latest_sec = sec[-1]
            if base and (latest_sec - base) / base * 100 > 10:
                found.append(_anomaly(
                    "high", "sec", f"Energy per unit produced rose in {month}",
                    f"{latest_sec:.2f} kWh/unit vs {base:.2f} average — machines are using more energy "
                    "for the same output (wear, idling, leaks or poor loading)."))
        peak = peak_analysis(site)
        if peak.get("utilisation") and peak["utilisation"] > 90:
            found.append(_anomaly(
                "high", "demand", f"Peak demand at {peak['utilisation']:.0f}% of contract",
                f"Peak {peak['peak_kw']:.0f} kW vs {peak['contract_kw']:.0f} kW contract demand. "
                "Exceeding it attracts penalty charges — stagger heavy machine start-ups."))
        if peak.get("night_base_kw") and peak.get("day_avg_kw") and peak["night_base_kw"] > peak["day_avg_kw"] * 0.35:
            found.append(_anomaly(
                "medium", "baseload", "High night-time base load",
                f"Between midnight and 5 am the plant still draws {peak['night_base_kw']:.0f} kW "
                f"({peak['night_base_kw'] / peak['day_avg_kw'] * 100:.0f}% of daytime). "
                "Compressors, lighting or idle machines are likely left on."))

    # 8. Poorly rated equipment among the big consumers
    for item in breakdown[:5]:
        if item["star"] and item["star"] <= 2 and item["kwh"] > 30:
            found.append(_anomaly(
                "low", "rating", f"{item['name']} has a {item['star']}-star rating",
                "Low-rated equipment among your top consumers — replacing it has a short payback.",
                device=item["name"]))

    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(found, key=lambda a: order[a["severity"]])


# ---------------------------------------------------------------------------- score
def efficiency_score(site, anomalies=None):
    """0-100 score with the reasons marks were lost, so the user can see how to improve."""
    anomalies = detect_anomalies(site) if anomalies is None else anomalies
    score, reasons = 100, []
    weights = {"high": 12, "medium": 6, "low": 3}
    penalty = min(sum(weights[a["severity"]] for a in anomalies), 45)
    if penalty:
        score -= penalty
        reasons.append({"points": -penalty, "reason": f"{len(anomalies)} issue(s) detected"})

    units = [r["units"] for r in site["readings"][-6:]]
    if len(units) >= 3 and mean(units) > 0:
        monthly_growth = trend_slope(units) / mean(units) * 100
        if monthly_growth > 3:
            pts = min(round(monthly_growth * 2), 20)
            score -= pts
            reasons.append({"points": -pts, "reason": f"usage trending up {monthly_growth:.1f}% per month"})
        elif monthly_growth < -3:
            score += 5
            reasons.append({"points": 5, "reason": f"usage trending down {abs(monthly_growth):.1f}% per month"})

    inten = intensity(site)
    if inten["status"] == "high":
        score -= 15
        reasons.append({"points": -15, "reason": f"{inten['value']} {inten['label']} is above typical ({inten['typical']})"})
    elif inten["status"] == "good":
        reasons.append({"points": 0, "reason": f"{inten['value']} {inten['label']} beats the benchmark"})

    score = max(0, min(100, score))
    grade = "A" if score >= 85 else "B" if score >= 70 else "C" if score >= 55 else "D" if score >= 40 else "E"
    return {"score": score, "grade": grade, "reasons": reasons}
