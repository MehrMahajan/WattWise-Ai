"""Create (or reset) the demo account with one realistic site per sector.

    python seed.py

Demo login: demo@wattwise.app / demo1234
"""

import json
import random
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

from wattwise import create_app
from wattwise.db import connect
from wattwise.engine import DEFAULT_TARIFFS, detect_category

DEMO_EMAIL = "demo@wattwise.app"
DEMO_PASSWORD = "demo1234"
MONTHS = ["2025-10", "2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04",
          "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
rng = random.Random(42)


def add_site(db, user_id, name, sector, city, occupants, budget=None, contract_kw=None):
    cur = db.execute("INSERT INTO sites (user_id, name, sector, city, occupants, budget, contract_kw, tariff_json) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (user_id, name, sector, city, occupants, budget, contract_kw,
                      json.dumps(DEFAULT_TARIFFS[sector])))
    return cur.lastrowid


def add_device(db, site_id, name, watts, qty, hours, star=None, area_id=None):
    cur = db.execute("INSERT INTO devices (site_id, area_id, name, category, watts, quantity, hours, star) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (site_id, area_id, name, detect_category(name), watts, qty, hours, star))
    return cur.lastrowid


def add_area(db, site_id, name, kind, floor=None, occupied=1):
    return db.execute("INSERT INTO areas (site_id, name, kind, floor, occupied) VALUES (?, ?, ?, ?, ?)",
                      (site_id, name, kind, floor, occupied)).lastrowid


def add_readings(db, site_id, units, production=None, occupancy=None, peak=None):
    for i, month in enumerate(MONTHS):
        db.execute("INSERT INTO readings (site_id, month, units, production, occupancy, peak_kw) VALUES (?, ?, ?, ?, ?, ?)",
                   (site_id, month, units[i], production[i] if production else None,
                    occupancy[i] if occupancy else None, peak[i] if peak else None))


def jitter(v, pct=0.06):
    return round(v * (1 + rng.uniform(-pct, pct)), 1)


# ---------------------------------------------------------------------------- home
def seed_home(db, uid):
    sid = add_site(db, uid, "Green Park Home", "home", "Delhi", occupants=4, budget=3500)
    for name, w, q, h, star in [
        ("Bedroom AC", 1500, 1, 6, 3), ("Living Room AC", 1800, 1, 4, 2), ("Ceiling fans", 75, 5, 10, None),
        ("Tube lights", 40, 6, 6, None), ("LED bulbs", 9, 8, 6, None), ("Refrigerator", 70, 1, 24, 2),
        ("Geyser", 2000, 1, 1.5, 3), ("Television", 120, 1, 9, 4), ("Washing machine", 500, 1, 1, 4),
        ("Water pump", 750, 1, 1, None), ("Wi-Fi router and laptop", 60, 1, 12, None), ("Microwave oven", 1200, 1, 0.5, None),
    ]:
        add_device(db, sid, name, w, q, h, star)
    add_readings(db, sid, [560, 430, 362, 341, 378, 515, 772, 905, 868, 702, 688, 641, 588, 702])


# ---------------------------------------------------------------------------- hotel
def seed_hotel(db, uid):
    sid = add_site(db, uid, "Hotel Sea Breeze", "hospitality", "Goa", occupants=24, budget=420000, contract_kw=200)
    vacant = {"Room 103", "Room 207", "Room 302", "Room 303", "Room 304", "Room 306", "Room 308"}
    room_ids = {}
    for floor in (1, 2, 3):
        for n in range(1, 9):
            name = f"Room {floor}{n:02d}"
            room_ids[name] = add_area(db, sid, name, "room", floor, 0 if name in vacant else 1)
    commons = {
        "Lobby & Reception": (0, 2150), "Restaurant Kitchen": (0, 3650), "Laundry": (0, 5100),
        "Corridors – Floor 1": (1, 610), "Corridors – Floor 2": (2, 600), "Corridors – Floor 3": (3, 640),
    }
    common_ids = {n: add_area(db, sid, n, "common", f) for n, (f, _) in commons.items()}

    for name, w, q, h, star in [
        ("Room ACs 1.5T", 1500, 24, 8, 3), ("Room lighting CFL", 20, 144, 8, None), ("Mini bars", 60, 24, 24, 2),
        ("Room TVs", 100, 24, 5, None), ("Central water heater", 18000, 1, 8, None),
        ("Kitchen equipment", 12000, 1, 10, None), ("Laundry machines", 6000, 2, 14, 3),
        ("Lifts", 7500, 2, 4, None), ("Lobby and corridor lights", 40, 60, 24, None), ("Water pumps", 3700, 2, 6, None),
    ]:
        add_device(db, sid, name, w, q, h, star)

    occupancy = [72, 85, 93, 90, 84, 70, 58, 52, 40, 45, 50, 62, 78, 81]
    units = [26100, 28900, 30400, 29800, 28600, 27400, 28900, 30100, 25200, 24400, 25100, 26600, 26900, 33150]
    peaks = [168, 176, 181, 178, 172, 170, 182, 188, 160, 155, 158, 166, 171, 196]
    add_readings(db, sid, units, occupancy=occupancy, peak=peaks)

    for month, scale in (("2026-10", 0.86), ("2026-11", 1.0)):
        for name, aid in room_ids.items():
            if name == "Room 305":
                kwh = 990
            elif name in vacant:
                kwh = 40 if name in ("Room 103", "Room 207") else 205   # floor 3 vacant rooms: ACs left on
            else:
                kwh = rng.uniform(360, 450)
            db.execute("INSERT INTO area_readings (site_id, area_id, month, units) VALUES (?, ?, ?, ?)",
                       (sid, aid, month, round(kwh * scale, 1)))
        for name, aid in common_ids.items():
            db.execute("INSERT INTO area_readings (site_id, area_id, month, units) VALUES (?, ?, ?, ?)",
                       (sid, aid, month, jitter(commons[name][1] * scale, 0.03)))


# ---------------------------------------------------------------------------- hostel
def seed_hostel(db, uid):
    sid = add_site(db, uid, "Boys Hostel – Block A", "hostel", "Pune", occupants=120, budget=95000)
    vacant = {"Room 006", "Room 109", "Room 310"}
    room_ids = {}
    for floor in range(4):
        for n in range(1, 11):
            name = f"Room {floor}{n:02d}"
            room_ids[name] = add_area(db, sid, name, "room", floor, 0 if name in vacant else 1)
    commons = {"Mess & Kitchen": (0, 1950), "Common Room": (0, 420)}
    for f in range(4):
        commons[f"Washrooms – Floor {f}"] = (f, 380 if f != 2 else 690)
    common_ids = {n: add_area(db, sid, n, "common", fl) for n, (fl, _) in commons.items()}

    for name, w, q, h, star in [
        ("Ceiling fans", 75, 40, 14, None), ("Tube lights", 40, 80, 10, None), ("Water heaters", 2000, 8, 4, 2),
        ("Mess kitchen equipment", 8000, 1, 8, None), ("Water coolers", 500, 4, 24, 3), ("Water pump", 3700, 1, 5, None),
        ("Wi-Fi routers", 20, 10, 24, None), ("Washing machines", 500, 4, 3, None), ("Common room TV", 150, 2, 10, None),
    ]:
        add_device(db, sid, name, w, q, h, star)

    occupancy = [96, 97, 95, 98, 97, 96, 92, 35, 20, 88, 97, 98, 97, 98]
    units = [9100, 8800, 9300, 9600, 8700, 8900, 10200, 4600, 3200, 9100, 9400, 9500, 9300, 10650]
    add_readings(db, sid, units, occupancy=occupancy)

    for month, scale in (("2026-10", 0.88), ("2026-11", 1.0)):
        for name, aid in room_ids.items():
            if name == "Room 214":
                kwh = 420     # room heater
            elif name == "Room 307":
                kwh = 310
            elif name in vacant:
                kwh = 62      # fans and lights left on
            else:
                kwh = rng.uniform(92, 138)
            db.execute("INSERT INTO area_readings (site_id, area_id, month, units) VALUES (?, ?, ?, ?)",
                       (sid, aid, month, round(kwh * scale, 1)))
        for name, aid in common_ids.items():
            db.execute("INSERT INTO area_readings (site_id, area_id, month, units) VALUES (?, ?, ?, ?)",
                       (sid, aid, month, jitter(commons[name][1] * scale, 0.03)))


# ---------------------------------------------------------------------------- factory
def seed_factory(db, uid):
    sid = add_site(db, uid, "Precision Components – Unit 2", "industry", "Chakan, Pune",
                   occupants=85, budget=1600000, contract_kw=450)
    line_a = add_area(db, sid, "Line A – Machining", "line")
    line_b = add_area(db, sid, "Line B – Pressing & Moulding", "line")
    utilities = add_area(db, sid, "Utilities", "zone")
    admin = add_area(db, sid, "Admin Block", "zone")

    machines = {}
    for name, w, q, h, star, area in [
        ("CNC Machining Centre", 15000, 4, 18, None, line_a), ("Conveyor motors", 3700, 6, 18, None, line_a),
        ("Hydraulic Press", 22000, 2, 16, None, line_b), ("Injection Moulding Machine", 30000, 2, 16, None, line_b),
        ("Induction Furnace", 75000, 1, 10, None, line_b), ("Air Compressor 50HP", 37000, 1, 22, None, utilities),
        ("Cooling Tower & Pumps", 11000, 1, 20, None, utilities), ("Shop-floor High Bay Lights", 150, 60, 24, None, utilities),
        ("Office ACs", 1800, 4, 9, 2, admin),
    ]:
        machines[name] = add_device(db, sid, name, w, q, h, star, area)

    production = [44200, 45100, 43800, 46000, 45500, 47200, 46100, 44900, 43000, 44700, 45800, 46300, 45200, 41000]
    sec = [3.62, 3.60, 3.65, 3.58, 3.61, 3.59, 3.63, 3.66, 3.70, 3.64, 3.62, 3.60, 3.68, 4.21]
    units = [round(p * s) for p, s in zip(production, sec)]
    peaks = [388, 392, 380, 395, 397, 401, 405, 399, 386, 390, 398, 402, 409, 437]
    add_readings(db, sid, units, production=production, peak=peaks)

    for month, scale in (("2026-10", 0.93), ("2026-11", 1.0)):
        for name, kwh in (("Air Compressor 50HP", 31800), ("Induction Furnace", 24100), ("CNC Machining Centre", 33900)):
            db.execute("INSERT INTO area_readings (site_id, device_id, month, units) VALUES (?, ?, ?, ?)",
                       (sid, machines[name], month, round(kwh * scale)))

    # 7 days of 15-minute load profile: two shifts, lunch dip, night base load from compressor + lights
    start = datetime(2026, 11, 23)
    for step in range(7 * 96):
        ts = start + timedelta(minutes=15 * step)
        h = ts.hour + ts.minute / 60
        if 6 <= h < 22:
            kw = 330 + 60 * (1 if 9 <= h < 12 or 14 <= h < 18 else 0) - (70 if 13 <= h < 13.75 else 0)
        else:
            kw = 145
        if ts.weekday() == 6:
            kw *= 0.45
        kw += rng.uniform(-18, 18)
        if ts.weekday() == 2 and ts.hour == 10 and ts.minute == 15:
            kw = 437   # simultaneous start-up of furnace and presses
        db.execute("INSERT INTO load_profile (site_id, ts, kw) VALUES (?, ?, ?)",
                   (sid, ts.strftime("%Y-%m-%d %H:%M"), round(kw, 1)))


def seed(database=None):
    app = create_app()
    db = connect(database or app.config["DATABASE"])
    db.execute("DELETE FROM users WHERE email = ?", (DEMO_EMAIL,))   # cascades to the demo sites
    uid = db.execute("INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                     ("Demo User", DEMO_EMAIL, generate_password_hash(DEMO_PASSWORD))).lastrowid
    seed_home(db, uid)
    seed_hotel(db, uid)
    seed_hostel(db, uid)
    seed_factory(db, uid)
    db.commit()
    db.close()
    print(f"Demo data ready. Log in with {DEMO_EMAIL} / {DEMO_PASSWORD}")


if __name__ == "__main__":
    seed()
