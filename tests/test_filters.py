"""Tests for the number-formatting filters used on every WattWise page."""

import pytest

from wattwise import create_app


@pytest.fixture
def filters(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    app = create_app({"DATABASE": str(tmp_path / "test.db"), "SECRET_KEY": "test"})
    with app.test_request_context():
        yield app.jinja_env.filters


def test_money_uses_rupee_symbol_and_commas(filters):
    assert filters["money"](125000) == "₹125,000"


def test_money_with_decimals(filters):
    assert filters["money"](1234.5, 2) == "₹1,234.50"


def test_num_formats_large_numbers(filters):
    assert filters["num"](1500000) == "1,500,000"


def test_pct_shows_sign_by_default(filters):
    assert filters["pct"](12.345) == "+12.3%"
    assert filters["pct"](-4.0) == "-4.0%"


def test_pct_without_sign(filters):
    assert filters["pct"](8.4, 1, False) == "8.4%"


def test_month_name(filters):
    assert filters["month_name"]("2026-12") == "Dec 2026"


@pytest.mark.parametrize("name", ["money", "num", "pct", "month_name"])
def test_missing_value_shows_dash(filters, name):
    assert filters[name](None) == "—"


def test_bad_month_is_returned_unchanged(filters):
    assert filters["month_name"]("not-a-month") == "not-a-month"