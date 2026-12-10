"""WattWise analysis engine. Pure Python: no Flask, no database, easy to test.

`snapshot(site)` gathers everything the dashboards, reports and the AI assistant use.
"""

from .analytics import (  # noqa: F401
    BENCHMARKS, SECTOR_LABELS, area_breakdown, category_breakdown, common_vs_rooms,
    current_peak, current_units, detect_anomalies, device_breakdown, device_kwh,
    efficiency_score, estimated_units, floor_breakdown, intensity, monthly_series,
    occupancy_split, peak_analysis,
)
from .categories import CATEGORIES, SECTOR_DEFAULT_CATEGORIES, detect_category  # noqa: F401
from .forecast import forecast  # noqa: F401
from .recommend import recommendations, what_if  # noqa: F401
from .tariff import (  # noqa: F401
    CO2_KG_PER_KWH, DEFAULT_TARIFFS, bill_total, calculate_bill, units_for_budget, validate_tariff,
)


def snapshot(site):
    """One consistent view of a site used by every page and by the AI."""
    tariff = site["tariff"]
    units = current_units(site)
    peak = current_peak(site)
    series = monthly_series(site)
    anomalies = detect_anomalies(site)
    score = efficiency_score(site, anomalies)
    recs = recommendations(site)
    fc = forecast(site["readings"], tariff, months=3, peak_kw=peak)
    budget = site.get("budget")
    next_bill = fc["points"][0]["bill"] if fc["ok"] else None

    snap = {
        "site": {"id": site["id"], "name": site["name"], "sector": site["sector"],
                 "sector_label": SECTOR_LABELS[site["sector"]], "city": site.get("city"),
                 "occupants": site.get("occupants"), "budget": budget,
                 "contract_kw": site.get("contract_kw")},
        "latest_month": series[-1]["month"] if series else None,
        "units": round(units, 1),
        "units_source": "meter" if site["readings"] else "equipment estimate",
        "bill": calculate_bill(units, tariff, peak),
        "change": series[-1]["change"] if series else None,
        "estimated_units": round(estimated_units(site), 1),
        "co2_kg": round(units * CO2_KG_PER_KWH, 0),
        "series": series,
        "devices": device_breakdown(site),
        "categories": category_breakdown(site),
        "intensity": intensity(site),
        "anomalies": anomalies,
        "score": score,
        "recommendations": recs,
        "savings_potential": round(sum(r["money_saved"] for r in recs[:5]), 0),
        "forecast": fc,
        "budget_status": None,
    }
    if budget and next_bill is not None:
        snap["budget_status"] = {
            "budget": budget, "predicted": next_bill, "over": next_bill > budget,
            "difference": round(abs(next_bill - budget), 0),
            "max_units": units_for_budget(budget, tariff, peak),
        }
    if site["sector"] in ("hospitality", "hostel"):
        snap["floors"] = floor_breakdown(site)
        snap["occupancy"] = occupancy_split(site)
        snap["common"] = common_vs_rooms(site)
    if site["areas"]:
        snap["areas"], snap["areas_month"] = area_breakdown(site)
    if site["sector"] == "industry":
        snap["peak"] = peak_analysis(site)
    return snap
