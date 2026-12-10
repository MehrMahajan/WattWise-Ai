"""SQLite database: schema, connection handling and small query helpers.

One shared model serves all four sectors:

    user -> site (home / hotel / hostel / factory)
              -> areas    (rooms, floors, common areas, production lines)
              -> devices  (appliances, equipment, machines), optionally in an area
              -> readings      (monthly meter reading for the whole site)
              -> area_readings (monthly sub-meter reading for one area or device)
              -> load_profile  (15-minute kW samples, used for peak demand)
"""

import json
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    currency      TEXT NOT NULL DEFAULT '₹',
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sites (
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,
    sector        TEXT NOT NULL CHECK (sector IN ('home','hospitality','hostel','industry')),
    city          TEXT,
    occupants     INTEGER,          -- people (home), residents (hostel), rooms (hotel)
    budget        REAL,             -- monthly bill budget
    contract_kw   REAL,             -- sanctioned / contract demand (industry)
    tariff_json   TEXT NOT NULL,    -- slabs, fixed charge, tax, demand charge
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS areas (
    id        INTEGER PRIMARY KEY,
    site_id   INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    name      TEXT NOT NULL,
    kind      TEXT NOT NULL CHECK (kind IN ('room','floor','common','line','zone')),
    floor     INTEGER,
    occupied  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS devices (
    id         INTEGER PRIMARY KEY,
    site_id    INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    area_id    INTEGER REFERENCES areas(id) ON DELETE SET NULL,
    name       TEXT NOT NULL,
    category   TEXT NOT NULL,
    watts      REAL NOT NULL CHECK (watts > 0),
    quantity   INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    hours      REAL NOT NULL CHECK (hours >= 0 AND hours <= 24),
    star       INTEGER          -- energy star rating 1-5, NULL if unknown
);

CREATE TABLE IF NOT EXISTS readings (
    id          INTEGER PRIMARY KEY,
    site_id     INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    month       TEXT NOT NULL,           -- YYYY-MM
    units       REAL NOT NULL CHECK (units >= 0),
    production  REAL,                    -- units produced (industry)
    occupancy   REAL,                    -- % occupancy (hotel / hostel)
    peak_kw     REAL,                    -- maximum demand that month
    UNIQUE (site_id, month)
);

CREATE TABLE IF NOT EXISTS area_readings (
    id        INTEGER PRIMARY KEY,
    site_id   INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    area_id   INTEGER REFERENCES areas(id) ON DELETE CASCADE,
    device_id INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    month     TEXT NOT NULL,
    units     REAL NOT NULL CHECK (units >= 0)
);

CREATE TABLE IF NOT EXISTS load_profile (
    id      INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    ts      TEXT NOT NULL,     -- YYYY-MM-DD HH:MM
    kw      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id         INTEGER PRIMARY KEY,
    site_id    INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    role       TEXT NOT NULL CHECK (role IN ('user','assistant')),
    content    TEXT NOT NULL,
    tools_used TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_readings_site ON readings(site_id, month);
CREATE INDEX IF NOT EXISTS idx_area_readings ON area_readings(site_id, month);
CREATE INDEX IF NOT EXISTS idx_devices_site ON devices(site_id);
CREATE INDEX IF NOT EXISTS idx_load_site ON load_profile(site_id, ts);
"""


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()


def rows(sql, params=()):
    return [dict(r) for r in get_db().execute(sql, params).fetchall()]


def one(sql, params=()):
    r = get_db().execute(sql, params).fetchone()
    return dict(r) if r else None


def execute(sql, params=()):
    db = get_db()
    cur = db.execute(sql, params)
    db.commit()
    return cur.lastrowid


def load_site(site_id):
    """Everything the engine needs about one site, as plain Python data."""
    site = one("SELECT * FROM sites WHERE id = ?", (site_id,))
    if not site:
        return None
    site["tariff"] = json.loads(site.pop("tariff_json"))
    site["areas"] = rows("SELECT * FROM areas WHERE site_id = ? ORDER BY floor, name", (site_id,))
    site["devices"] = rows(
        "SELECT d.*, a.name AS area_name, a.floor AS area_floor, a.occupied AS area_occupied, a.kind AS area_kind "
        "FROM devices d LEFT JOIN areas a ON a.id = d.area_id WHERE d.site_id = ? ORDER BY d.name",
        (site_id,))
    site["readings"] = rows("SELECT * FROM readings WHERE site_id = ? ORDER BY month", (site_id,))
    site["area_readings"] = rows(
        "SELECT * FROM area_readings WHERE site_id = ? ORDER BY month", (site_id,))
    site["load_profile"] = rows(
        "SELECT ts, kw FROM load_profile WHERE site_id = ? ORDER BY ts", (site_id,))
    return site
