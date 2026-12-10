"""Electricity tariffs and bill calculation.

A tariff is a plain dict so it can be stored as JSON per site and edited in Settings:

    {
      "slabs": [[100, 5.0], [300, 8.0], [null, 12.0]],   # [units up to, rate]; null = no limit
      "fixed_charge": 50,        # per month
      "demand_charge": 0,        # per kW of monthly peak demand (industry / commercial)
      "tax_percent": 5           # electricity duty / tax on the energy + fixed + demand charges
    }
"""

DEFAULT_TARIFFS = {
    "home": {"slabs": [[100, 5.0], [300, 8.0], [None, 12.0]],
             "fixed_charge": 50, "demand_charge": 0, "tax_percent": 5},
    "hostel": {"slabs": [[None, 8.5]],
               "fixed_charge": 1500, "demand_charge": 0, "tax_percent": 5},
    "hospitality": {"slabs": [[None, 10.5]],
                    "fixed_charge": 3000, "demand_charge": 250, "tax_percent": 8},
    "industry": {"slabs": [[None, 7.8]],
                 "fixed_charge": 5000, "demand_charge": 380, "tax_percent": 5},
}

CO2_KG_PER_KWH = 0.71  # average grid emission factor (India, CEA)


def energy_charge(units, slabs):
    """Charge for `units` kWh walking through the slabs. 250 units on 100@5,300@8 -> 100*5 + 150*8."""
    units = max(float(units), 0.0)
    charge, lower = 0.0, 0.0
    for limit, rate in slabs:
        if limit is None or units <= limit:
            return charge + (units - lower) * rate
        charge += (limit - lower) * rate
        lower = limit
    # slabs without an open-ended last slab: bill the rest at the last rate
    return charge + (units - lower) * slabs[-1][1] if slabs else 0.0


def calculate_bill(units, tariff, peak_kw=None):
    """Full bill breakdown for one month."""
    energy = energy_charge(units, tariff["slabs"])
    fixed = float(tariff.get("fixed_charge", 0) or 0)
    demand = float(tariff.get("demand_charge", 0) or 0) * float(peak_kw or 0)
    subtotal = energy + fixed + demand
    tax = subtotal * float(tariff.get("tax_percent", 0) or 0) / 100
    return {"energy": round(energy, 2), "fixed": round(fixed, 2), "demand": round(demand, 2),
            "tax": round(tax, 2), "total": round(subtotal + tax, 2)}


def bill_total(units, tariff, peak_kw=None):
    return calculate_bill(units, tariff, peak_kw)["total"]


def marginal_saving(total_units, saved_units, tariff, peak_kw=None):
    """Money saved by cutting `saved_units` from a month of `total_units` (respects slabs)."""
    saved_units = min(max(saved_units, 0), total_units)
    return round(bill_total(total_units, tariff, peak_kw)
                 - bill_total(total_units - saved_units, tariff, peak_kw), 2)


def units_for_budget(budget, tariff, peak_kw=None):
    """Largest number of units whose total bill stays within `budget` (exact, no loop over units)."""
    tax_factor = 1 + float(tariff.get("tax_percent", 0) or 0) / 100
    fixed = float(tariff.get("fixed_charge", 0) or 0)
    demand = float(tariff.get("demand_charge", 0) or 0) * float(peak_kw or 0)
    money_for_energy = budget / tax_factor - fixed - demand
    if money_for_energy <= 0:
        return 0.0
    units, lower = 0.0, 0.0
    for limit, rate in tariff["slabs"]:
        slab_size = None if limit is None else limit - lower
        slab_cost = None if slab_size is None else slab_size * rate
        if slab_cost is None or money_for_energy <= slab_cost:
            return round(units + money_for_energy / rate, 1)
        money_for_energy -= slab_cost
        units += slab_size
        lower = limit
    return round(units + money_for_energy / tariff["slabs"][-1][1], 1)


def validate_tariff(tariff):
    """Return a list of problems with a user-edited tariff (empty list = valid)."""
    problems = []
    slabs = tariff.get("slabs") or []
    if not slabs:
        problems.append("Add at least one slab.")
    previous = 0
    for i, slab in enumerate(slabs):
        limit, rate = slab
        if rate is None or rate < 0:
            problems.append(f"Slab {i + 1}: rate must be zero or more.")
        if limit is None and i != len(slabs) - 1:
            problems.append("Only the last slab can be open-ended.")
        if limit is not None and limit <= previous:
            problems.append(f"Slab {i + 1}: limits must increase.")
        previous = limit if limit is not None else previous
    for key in ("fixed_charge", "demand_charge", "tax_percent"):
        if float(tariff.get(key, 0) or 0) < 0:
            problems.append(f"{key.replace('_', ' ').title()} cannot be negative.")
    return problems
