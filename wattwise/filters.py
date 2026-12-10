"""Jinja filters for consistent number formatting."""

from datetime import datetime

from flask import g


def register_filters(app):
    @app.template_filter("money")
    def money(value, decimals=0):
        if value is None:
            return "—"
        currency = (g.user or {}).get("currency", "₹") if g.get("user") else "₹"
        return f"{currency}{value:,.{decimals}f}"

    @app.template_filter("num")
    def num(value, decimals=0):
        if value is None:
            return "—"
        return f"{value:,.{decimals}f}"

    @app.template_filter("pct")
    def pct(value, decimals=1, sign=True):
        if value is None:
            return "—"
        return f"{value:+.{decimals}f}%" if sign else f"{value:.{decimals}f}%"

    @app.template_filter("month_name")
    def month_name(value):
        if not value:
            return "—"
        try:
            return datetime.strptime(value, "%Y-%m").strftime("%b %Y")
        except ValueError:
            return value
