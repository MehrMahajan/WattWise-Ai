import re

import pytest

from wattwise import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    return create_app({"DATABASE": str(tmp_path / "test.db"), "SECRET_KEY": "test"})


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client, url="/login"):
    html = client.get(url).get_data(as_text=True)
    return re.search(r'name="csrf-token" content="([0-9a-f]+)"', html).group(1)


def register(client, email="a@example.com"):
    token = csrf(client, "/register")
    return client.post("/register", data={"csrf_token": token, "name": "Asha", "email": email,
                                          "password": "secret123", "sector": "home"})


def create_site(client, sector="home"):
    token = csrf(client, "/sites/new")
    r = client.post("/sites/new", data={"csrf_token": token, "sector": sector, "name": "My Home", "occupants": "4"})
    return int(re.search(r"/sites/(\d+)/", r.headers["Location"]).group(1)), token


def test_landing_and_auth_pages_render(client):
    for url in ("/", "/login", "/register"):
        assert client.get(url).status_code == 200


def test_pages_require_login(client):
    r = client.get("/dashboard")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_post_without_csrf_is_rejected(client):
    assert client.post("/login", data={"email": "x@y.z", "password": "nope"}).status_code == 400


def test_full_flow_and_offline_assistant(client):
    assert register(client).status_code == 302
    site_id, token = create_site(client)
    r = client.post(f"/sites/{site_id}/devices", data={"csrf_token": token, "name": "Bedroom AC", "watts": "1500",
                                                       "hours": "8", "quantity": "1", "category": "auto"})
    assert r.status_code == 302
    for month, units in (("2026-09", 300), ("2026-10", 320), ("2026-11", 420)):
        client.post(f"/sites/{site_id}/readings", data={"csrf_token": token, "month": month, "units": str(units)})

    for path in ("", "/equipment", "/readings", "/assistant", "/what-if", "/report", "/settings"):
        assert client.get(f"/sites/{site_id}{path}").status_code == 200, path
    for path in ("/dashboard", "/reports", "/profile", "/sector/home"):
        assert client.get(path).status_code in (200, 302), path

    r = client.post(f"/api/sites/{site_id}/chat", json={"message": "Predict next month and give saving tips"},
                    headers={"X-CSRF-Token": token})
    data = r.get_json()
    assert r.status_code == 200 and data["mode"] == "offline"
    assert "Forecast" in data["answer"] and "get_forecast" in data["tools"]

    r = client.post(f"/api/sites/{site_id}/what-if", json={"changes": [{"device_id": 1, "hours": 4}]},
                    headers={"X-CSRF-Token": token})
    assert r.get_json()["monthly_saving"] > 0

    r = client.post(f"/api/sites/{site_id}/report-summary", headers={"X-CSRF-Token": token})
    assert "Outlook" in r.get_json()["summary"]


def test_cannot_open_another_users_site(app):
    owner, intruder = app.test_client(), app.test_client()
    register(owner, "owner@example.com")
    site_id, _ = create_site(owner)
    register(intruder, "intruder@example.com")
    assert intruder.get(f"/sites/{site_id}").status_code == 404
    token = csrf(intruder, "/sites/new")
    r = intruder.post(f"/api/sites/{site_id}/chat", json={"message": "hi"}, headers={"X-CSRF-Token": token})
    assert r.status_code == 404


def test_invalid_reading_is_rejected(client):
    register(client)
    site_id, token = create_site(client)
    r = client.post(f"/sites/{site_id}/readings", data={"csrf_token": token, "month": "2026-11",
                                                        "previous": "500", "current": "400"}, follow_redirects=True)
    assert "can&#39;t be lower" in r.get_data(as_text=True)


def test_csv_import(client):
    import io
    register(client)
    site_id, token = create_site(client)
    data = {"csrf_token": token, "kind": "monthly",
            "file": (io.BytesIO(b"month,units\n2026-09,300\n2026-10,310\nbad,row\n"), "r.csv")}
    r = client.post(f"/sites/{site_id}/import", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert "Imported 2 row(s), skipped 1" in r.get_data(as_text=True)
