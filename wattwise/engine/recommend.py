"""Recommendations with estimated savings and payback, and the what-if simulator."""

from .analytics import (
    area_breakdown, current_peak, current_units, device_kwh, occupancy_split, peak_analysis,
)
from .categories import UPGRADES, category_info, max_hours
from .tariff import CO2_KG_PER_KWH as CO2_FACTOR, bill_total, marginal_saving


def _rec(site, title, detail, kwh_saved, cost=0, effort="low", category="behaviour", target=None,
         extra_money=0.0):
    total = current_units(site)
    peak = current_peak(site)
    money = marginal_saving(total, kwh_saved, site["tariff"], peak) + extra_money
    return {
        "title": title, "detail": detail, "category": category, "target": target, "effort": effort,
        "kwh_saved": round(kwh_saved, 1), "money_saved": round(money, 0),
        "yearly_saving": round(money * 12, 0), "cost": cost,
        "payback_months": round(cost / money, 1) if cost and money > 0 else (0 if not cost else None),
        "co2_kg_year": round(kwh_saved * 12 * CO2_FACTOR, 0),
    }


def recommendations(site, limit=None):
    recs = []

    for d in site["devices"]:
        info = category_info(d["category"])
        kwh = device_kwh(d)
        if kwh <= 0:
            continue

        # 1. Cut excess running hours down to the normal limit for this type
        limit = max_hours(d["category"], site["sector"])
        if not info["always_on"] and d["hours"] > limit:
            saved = kwh * (1 - limit / d["hours"])
            recs.append(_rec(site, f"Cut {d['name']} to {limit} h/day",
                             f"It runs {d['hours']:g} h/day. {info['tip']}", saved,
                             category="behaviour", target=d["name"]))

        # 2. Equipment upgrade
        up = UPGRADES.get(d["category"])
        if up and up["applies"](d):
            factor = up["factor"] if up["factor"] else min(up["new_watts"] / d["watts"], 1)
            saved = kwh * (1 - factor)
            if saved >= 5:
                recs.append(_rec(site, f"{up['action']} — {d['name']}",
                                 f"Expected to cut its energy by about {(1 - factor) * 100:.0f}%. {info['tip']}",
                                 saved, cost=up["cost"] * d["quantity"], effort="medium",
                                 category="upgrade", target=d["name"]))

        # 3. AC setpoint: every degree higher saves roughly 6%
        if d["category"] == "ac" and kwh > 50:
            recs.append(_rec(site, f"Raise {d['name']} setpoint by 2 °C",
                             "Each degree warmer saves about 6% of AC energy. 24–26 °C is comfortable for most people.",
                             kwh * 0.12, category="behaviour", target=d["name"]))

    sector = site["sector"]
    if sector in ("hospitality", "hostel"):
        occ = occupancy_split(site)
        if occ["vacant_total"] > 20:
            saved = occ["vacant_total"] * 0.8
            title = "Key-card energy savers in all rooms" if sector == "hospitality" else "Auto cut-off for vacant rooms"
            recs.append(_rec(site, title,
                             f"Vacant rooms used {occ['vacant_total']:.0f} kWh. A key-card / occupancy switch "
                             "turns off AC, lights and sockets when nobody is inside.",
                             saved, cost=2500 * max(occ["vacant_rooms"] + occ["occupied_rooms"], 1),
                             effort="medium", category="automation"))
        areas, _ = area_breakdown(site)
        common = sum(a["kwh"] for a in areas if a["kind"] == "common")
        if common > 50:
            recs.append(_rec(site, "Motion sensors and timers in common areas",
                             f"Common areas use {common:.0f} kWh. Sensors in corridors, washrooms and stairs "
                             "usually save around 30% of that lighting and ventilation load.",
                             common * 0.3, cost=1800 * max(len([a for a in areas if a['kind'] == 'common']), 1),
                             effort="low", category="automation"))

    if sector == "industry":
        peak = peak_analysis(site)
        demand_rate = float(site["tariff"].get("demand_charge") or 0)
        if peak.get("peak_kw") and demand_rate:
            cut = peak["peak_kw"] * 0.1
            recs.append(_rec(site, "Stagger machine start-ups to shave 10% off peak demand",
                             f"Peak demand is {peak['peak_kw']:.0f} kW. Starting heavy machines 15 minutes apart "
                             f"and shifting batch loads lowers the demand charge ({demand_rate:.0f} per kW).",
                             0, effort="low", category="demand", extra_money=cut * demand_rate * 1.05))
        if peak.get("night_base_kw") and peak.get("day_avg_kw") and peak["night_base_kw"] > peak["day_avg_kw"] * 0.35:
            # assume half of the excess night load can be switched off for 6 h a night
            idle = (peak["night_base_kw"] - peak["day_avg_kw"] * 0.15) * 0.5 * 6 * 30
            recs.append(_rec(site, "Shut down idle machines and compressors at night",
                             f"Night base load is {peak['night_base_kw']:.0f} kW. A shutdown checklist for the last "
                             "shift can remove most of it.", max(idle, 0), category="behaviour"))

    recs = [r for r in recs if r["money_saved"] > 0]
    # Keep the best idea per device so the list is not repetitive.
    seen, unique = set(), []
    for r in sorted(recs, key=lambda r: -r["money_saved"]):
        key = (r["target"], r["category"])
        if r["target"] and key in seen:
            continue
        seen.add(key)
        unique.append(r)
    return unique[:limit] if limit else unique


def what_if(site, changes, ac_setpoint_up=0, peak_shave_percent=0):
    """Simulate changes without saving them.

    changes: list of {"device_id": int, "hours": float?, "watts": float?, "quantity": int?}
    """
    by_id = {c["device_id"]: c for c in changes}
    before_units = current_units(site)
    est_before = sum(device_kwh(d) for d in site["devices"])
    est_after, details = 0.0, []
    for d in site["devices"]:
        new = dict(d)
        c = by_id.get(d["id"], {})
        for key in ("hours", "watts", "quantity"):
            if c.get(key) is not None:
                new[key] = float(c[key]) if key != "quantity" else int(c[key])
        if d["category"] == "ac" and ac_setpoint_up:
            new["watts"] = new["watts"] * max(1 - 0.06 * ac_setpoint_up, 0.4)
        old_kwh, new_kwh = device_kwh(d), device_kwh(new)
        est_after += new_kwh
        if abs(old_kwh - new_kwh) > 0.05:
            details.append({"name": d["name"], "before": round(old_kwh, 1), "after": round(new_kwh, 1)})

    saved_units = est_before - est_after          # negative if the change uses more energy
    after_units = max(before_units - saved_units, 0)
    peak = current_peak(site)
    new_peak = peak * (1 - peak_shave_percent / 100) if peak else None
    bill_before = bill_total(before_units, site["tariff"], peak)
    bill_after = bill_total(after_units, site["tariff"], new_peak)
    monthly = round(bill_before - bill_after, 2)
    return {
        "units_before": round(before_units, 1), "units_after": round(after_units, 1),
        "units_saved": round(before_units - after_units, 1),
        "bill_before": bill_before, "bill_after": bill_after,
        "monthly_saving": monthly, "yearly_saving": round(monthly * 12, 0),
        "co2_kg_year": round((before_units - after_units) * 12 * CO2_FACTOR, 0),
        "changed": details,
    }
