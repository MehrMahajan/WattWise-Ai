import pytest

from wattwise import engine
from wattwise.engine.categories import detect_category

HOME_TARIFF = {"slabs": [[100, 5.0], [300, 8.0], [None, 12.0]], "fixed_charge": 0, "demand_charge": 0, "tax_percent": 0}


def make_site(sector="home", devices=(), readings=(), areas=(), area_readings=(), profile=(), **extra):
    site = {"id": 1, "name": "Test", "sector": sector, "city": None, "occupants": 4, "budget": None,
            "contract_kw": None, "tariff": dict(HOME_TARIFF), "areas": list(areas), "area_readings": list(area_readings),
            "load_profile": list(profile), "devices": [], "readings": []}
    site.update(extra)
    for i, d in enumerate(devices, 1):
        site["devices"].append({"id": i, "area_id": None, "star": None, "quantity": 1,
                                "category": detect_category(d["name"]), **d})
    for i, (month, units) in enumerate(readings, 1):
        site["readings"].append({"id": i, "month": month, "units": units, "production": None,
                                 "occupancy": None, "peak_kw": None})
    return site


# ---------------------------------------------------------------------------- tariff
@pytest.mark.parametrize("units, expected", [(0, 0), (100, 500), (250, 100 * 5 + 150 * 8), (400, 500 + 1600 + 1200)])
def test_slab_bill(units, expected):
    assert engine.calculate_bill(units, HOME_TARIFF)["total"] == expected


def test_bill_includes_fixed_demand_and_tax():
    tariff = {"slabs": [[None, 10]], "fixed_charge": 100, "demand_charge": 50, "tax_percent": 10}
    bill = engine.calculate_bill(100, tariff, peak_kw=2)
    assert bill == {"energy": 1000, "fixed": 100, "demand": 100, "tax": 120, "total": 1320}


def test_units_for_budget_is_inverse_of_bill():
    for budget in (300, 500, 1500, 2600, 9000):
        units = engine.units_for_budget(budget, HOME_TARIFF)
        assert engine.bill_total(units, HOME_TARIFF) == pytest.approx(budget, abs=1)


def test_validate_tariff():
    assert engine.validate_tariff(HOME_TARIFF) == []
    assert engine.validate_tariff({"slabs": [[None, 5], [100, 6]]})          # open slab not last
    assert engine.validate_tariff({"slabs": [[200, 5], [100, 6]]})           # limits not increasing


# ---------------------------------------------------------------------------- categories
@pytest.mark.parametrize("name, category", [
    ("Washing Machine", "laundry"), ("Bedroom AC", "ac"), ("Room ACs 1.5T", "ac"), ("Vacuum cleaner", "other"),
    ("Tube lights", "lighting"), ("Air Compressor", "compressor"), ("Hydraulic Press", "motor"),
    ("Geyser", "water_heater"), ("Wi-Fi router", "network"), ("Mini bars", "fridge"),
])
def test_detect_category_uses_whole_words(name, category):
    assert detect_category(name) == category


# ---------------------------------------------------------------------------- analytics
def test_device_kwh():
    assert engine.device_kwh({"watts": 1500, "hours": 8, "quantity": 2}) == 720


def test_spike_detected_against_recent_average():
    site = make_site(readings=[("2026-08", 300), ("2026-09", 310), ("2026-10", 290), ("2026-11", 420)])
    kinds = [a["kind"] for a in engine.detect_anomalies(site)]
    assert "spike" in kinds


def test_no_share_warning_with_two_devices():
    site = make_site(devices=[{"name": "AC", "watts": 1500, "hours": 6}, {"name": "LED bulb", "watts": 9, "hours": 5}])
    assert not [a for a in engine.detect_anomalies(site) if a["kind"] == "share"]


def test_fridge_running_24h_is_normal_but_tv_is_not():
    site = make_site(devices=[{"name": "Fridge", "watts": 150, "hours": 24}, {"name": "TV", "watts": 100, "hours": 12}])
    flagged = [a["device"] for a in engine.detect_anomalies(site) if a["kind"] == "hours"]
    assert flagged == ["TV"]


def test_hotel_kitchen_hours_are_not_flagged():
    site = make_site("hospitality", devices=[{"name": "Kitchen equipment", "watts": 12000, "hours": 10}])
    assert not [a for a in engine.detect_anomalies(site) if a["kind"] == "hours"]


def test_room_outlier_and_vacant_rooms():
    areas = [{"id": i, "name": f"Room {i}", "kind": "room", "floor": 1, "occupied": 1 if i <= 6 else 0} for i in range(1, 9)]
    usage = {1: 400, 2: 410, 3: 390, 4: 420, 5: 405, 6: 1000, 7: 200, 8: 210}
    readings = [{"area_id": i, "device_id": None, "month": "2026-11", "units": u} for i, u in usage.items()]
    site = make_site("hospitality", areas=areas, area_readings=readings, occupants=8)
    kinds = {a["kind"] for a in engine.detect_anomalies(site)}
    assert {"outlier", "vacant"} <= kinds


def test_forecast_follows_linear_trend():
    readings = [{"month": f"2026-0{m}", "units": 100 + 10 * m} for m in range(1, 7)]
    fc = engine.forecast(readings, HOME_TARIFF, months=2)
    assert fc["ok"] and fc["direction"] == "rising"
    assert fc["points"][0]["month"] == "2026-07"
    assert fc["points"][0]["units"] == pytest.approx(170, abs=0.5)


def test_forecast_needs_two_readings():
    assert not engine.forecast([{"month": "2026-01", "units": 100}], HOME_TARIFF)["ok"]


def test_what_if_saves_money_and_does_not_modify_site():
    site = make_site(devices=[{"name": "AC", "watts": 1500, "hours": 8}], readings=[("2026-11", 360)])
    result = engine.what_if(site, [{"device_id": 1, "hours": 4}])
    assert result["units_saved"] == pytest.approx(180)
    assert result["monthly_saving"] > 0
    assert site["devices"][0]["hours"] == 8


def test_recommendations_have_positive_savings_and_payback():
    site = make_site(devices=[{"name": "Tube lights", "watts": 40, "hours": 8, "quantity": 10},
                              {"name": "AC", "watts": 1500, "hours": 12, "star": 2}],
                     readings=[("2026-10", 500), ("2026-11", 520)])
    recs = engine.recommendations(site)
    assert recs and all(r["money_saved"] > 0 for r in recs)
    assert any("LED" in r["title"] for r in recs)


def test_score_is_bounded_and_explained():
    site = make_site(devices=[{"name": "TV", "watts": 100, "hours": 20}], readings=[("2026-10", 100), ("2026-11", 400)])
    score = engine.efficiency_score(site)
    assert 0 <= score["score"] <= 100 and score["grade"] in "ABCDE" and score["reasons"]


def test_snapshot_works_with_empty_site():
    snap = engine.snapshot(make_site())
    assert snap["units"] == 0 and not snap["forecast"]["ok"]
