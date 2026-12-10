"""Consumption forecasting: linear trend + seasonality, with an uncertainty band."""

from math import sqrt

from .tariff import bill_total


def next_month(month):
    year, mon = map(int, month.split("-"))
    year, mon = (year + 1, 1) if mon == 12 else (year, mon + 1)
    return f"{year}-{mon:02d}"


def _fit_line(values):
    n = len(values)
    mx, my = (n - 1) / 2, sum(values) / n
    den = sum((x - mx) ** 2 for x in range(n)) or 1
    slope = sum((x - mx) * (y - my) for x, y in enumerate(values)) / den
    return my - slope * mx, slope


def _seasonal_factors(readings):
    """Ratio of each calendar month to its 12-month rolling level (needs 13+ months of data)."""
    if len(readings) < 13:
        return {}
    factors = {}
    for i in range(len(readings) - 12):
        window = readings[i:i + 12]
        level = sum(r["units"] for r in window) / 12
        if level > 0:
            for r in window:
                factors.setdefault(r["month"][5:], []).append(r["units"] / level)
    return {m: sum(v) / len(v) for m, v in factors.items()}


def forecast(readings, tariff, months=3, peak_kw=None):
    """Predict the next `months` months. Returns method, trend and a list of predictions."""
    if len(readings) < 2:
        return {"ok": False, "reason": "Add at least two monthly readings to forecast.", "points": []}

    history = readings[-12:]
    values = [r["units"] for r in history]
    seasonal = _seasonal_factors(readings)
    if seasonal:
        # remove seasonality before fitting the trend, add it back afterwards
        values = [r["units"] / seasonal.get(r["month"][5:], 1) for r in history]
    intercept, slope = _fit_line(values)

    residuals = [v - (intercept + slope * x) for x, v in enumerate(values)]
    spread = sqrt(sum(e * e for e in residuals) / max(len(values) - 2, 1)) if len(values) > 2 else abs(slope)

    points, month = [], readings[-1]["month"]
    for step in range(1, months + 1):
        month = next_month(month)
        x = len(values) - 1 + step
        base = max(intercept + slope * x, 0)
        factor = seasonal.get(month[5:], 1)
        units = base * factor
        band = 1.28 * spread * factor * sqrt(1 + step / len(values))   # ~80% interval
        points.append({"month": month, "units": round(units, 1),
                       "low": round(max(units - band, 0), 1), "high": round(units + band, 1),
                       "bill": bill_total(units, tariff, peak_kw)})

    avg = sum(r["units"] for r in history) / len(history)
    pct = slope / avg * 100 if avg else 0
    direction = "rising" if pct > 2 else "falling" if pct < -2 else "steady"
    return {"ok": True, "method": "trend + seasonality" if seasonal else "linear trend",
            "slope": round(slope, 1), "trend_percent": round(pct, 1), "direction": direction,
            "points": points}
