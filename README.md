# ⚡ WattWise AI: Smart Energy Management Platform

**Know where every unit of electricity goes, and cut the bill with AI.**

WattWise AI is a web application that analyses electricity consumption for **homes, hotels and resorts, college hostels and PGs, and factories**.
It finds what drives the bill, detects waste, forecasts next month's cost, and recommends fixes with the savings and payback worked out.
An AI Energy Assistant powered by **Claude** answers questions about your own data.

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![Claude](https://img.shields.io/badge/AI-Claude-D97757)
![Tests](https://img.shields.io/badge/tests-53%20passing-10B981)

---

## 📌 The problem

An electricity bill shows **one number**. It doesn't say which appliance, room or machine used the power.
Waste such as **vacant rooms with the AC on**, **idle machines running at night** or **corridor lights on 24 hours** goes unnoticed,
and nobody knows next month's bill until it arrives.

## 💡 The solution

One platform with a dashboard built for each sector, an analysis engine that calculates exact figures, and an AI assistant that explains them.

| Sector | What it analyses |
|---|---|
| 🏠 **Home** | Appliance-wise consumption, slab-tariff bills, top consumers, budget alerts, saving tips |
| 🏨 **Hospitality** | Room and floor heatmap, occupied vs vacant rooms, common areas, floor comparison, kWh per occupied room |
| 🏫 **Hostels** | Floor-wise and room-wise usage, common areas (mess, washrooms), outlier rooms, kWh per resident |
| 🏭 **Industry** | Machine-wise energy, kWh per unit produced, 15-minute load profile, peak demand vs contract, night base load |

---

## ✨ Features

- **Main dashboard:** all sites at a glance, with consumption, bills, savings found, CO₂ and an **efficiency score (A–E)** with reasons
- **🤖 AI Energy Assistant:** ask in plain English, for example "Which rooms use unusually high energy?"
- **🚨 Anomaly detection:** usage spikes, rooms far above their peers, vacant rooms consuming, rising energy per unit produced, demand near the contract limit
- **💡 Recommendations with ROI:** kWh saved, money saved per month and year, cost, payback period and CO₂ avoided
- **🔮 Forecasting:** trend + seasonality model for the next 3 months with an 80% range, and a budget alert
- **🧪 What-if simulator:** sliders for hours of use, LED/BLDC upgrades, AC setpoint and peak shaving, with the new bill shown instantly
- **📑 Monthly reports:** printable report (save as PDF) with an AI-written executive summary
- **⚙ Settings:** editable tariff (slabs, fixed charge, demand charge, tax), budget, contract demand, profile and password
- **📥 Data import:** CSV import for monthly readings and load profiles; sub-meter readings per room or machine
- **🔒 Security:** hashed passwords, CSRF protection, per-user data isolation
- **🌓 Light and dark mode**, works on phones
- **Offline mode :** works without an API key , using the built-in offline analyst
- **Four sectors : ** home, hospitality, hostels and insdustry in one platform 


---

## 🤖 How the AI works

The AI is a working part of the app, not a decorative chatbot. **The language model never does the arithmetic.**

```
You ask a question  →  Claude picks tools  →  WattWise engine calculates on your data  →  Claude explains the result
```

| Tool | Returns |
|---|---|
| `get_overview` | units, bill breakdown, change, score, intensity vs benchmark, budget status |
| `get_history` | monthly units, bills, % change, production / occupancy / peak |
| `get_breakdown` | by device, category, room/area or floor |
| `get_anomalies` | spikes, outliers, vacant rooms, rising kWh/unit, demand near contract, night load |
| `get_forecast` | trend + seasonality forecast with an 80% range |
| `get_recommendations` | actions ranked by savings, with cost, payback and CO₂ |
| `run_what_if` | before/after units and bill for any change |
| `get_peak_demand` | peak kW, load factor, hourly profile |
| `calculate_bill` | exact bill for any number of units, and units that fit a budget |

Every number in an answer can be traced back to a tool result, and the app shows which tools were used.
Without an API key, an **offline analyst** answers common questions from the same engine, so the app always works.

## 🧮 Key calculations

| What | Formula |
|---|---|
| Device energy | watts × hours/day × 30 × quantity ÷ 1000 (kWh/month) |
| Bill | slab energy charge + fixed charge + demand charge (kW × rate) + tax |
| Savings | marginal bill difference, so slab rates are respected |
| Forecast | least-squares trend on deseasonalised data × seasonal factor, ±1.28σ range |
| Outlier room | above 1.5× the median of similar rooms |
| Efficiency score | 100 − issue penalties − rising-trend penalty − above-benchmark penalty |
| CO₂ | kWh × 0.71 kg (Indian grid average) |
| Energy intensity | kWh per occupied room, per resident or per unit produced |

---

## 🚀 Getting started

**Requirements:** Python 3.10 or newer.

```bash
git clone https://github.com/<your-username>/wattwise-ai.git
cd wattwise-ai
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # then set SECRET_KEY, and ANTHROPIC_API_KEY for the full AI
python seed.py                     # demo account with a home, hotel, hostel and factory
python run.py                      # open http://127.0.0.1:5000
```

**Demo login:** `demo@wattwise.app` / `demo1234`

> On macOS, port 5000 may be used by AirPlay. Run `PORT=8000 python run.py` and open http://127.0.0.1:8000 instead.

**Run the tests:**

```bash
python -m pytest -q
```

---

## 🏗 Architecture

```
Browser (Jinja pages, Chart.js)
        │
Flask app (auth, CSRF, pages, JSON API)
        │
        ├── Analysis engine (pure Python: tariffs, analytics, forecast, recommendations)
        ├── Claude AI layer (tool use over the engine, offline fallback)
        │
SQLite database (one data model for all 4 sectors)
```

### Data model

```
user → site (home | hospitality | hostel | industry)
          ├── areas          rooms, floors, common areas, production lines
          ├── devices        appliances, equipment, machines (optionally inside an area)
          ├── readings       monthly meter: units, production, occupancy, peak kW
          ├── area_readings  sub-meter readings for a room or machine
          └── load_profile   15-minute kW samples
```

### Project structure

```
wattwise-ai/
├── run.py                 # starts the web server
├── .github/               # GitHub Actions workflow that runs the tests
├── seed.py                # demo data for all four sectors
├── requirements.txt
├── .env.example           # settings template (copy to .env)
├── wattwise/
│   ├── __init__.py        # app factory, CSRF protection
│   ├── db.py              # SQLite schema and queries
│   ├── auth.py            # register / login / logout
│   ├── views.py           # pages and forms
│   ├── api.py             # JSON endpoints: chat, what-if, AI report
│   ├── ai.py              # Claude tool-use loop + offline analyst
│   ├── filters.py        # number and date formatting
│   ├── engine/            # analysis engine (no Flask, fully tested)
│   │   ├── tariff.py      # slab bills, fixed/demand charges, tax, budget inverse
│   │   ├── categories.py  # device recognition, usage limits, upgrade options
│   │   ├── analytics.py   # breakdowns, intensity, peak demand, anomalies, score
│   │   ├── forecast.py    # trend + seasonality forecast with range
│   │   └── recommend.py   # recommendations with ROI, what-if simulator
│   ├── templates/         # HTML pages
│   └── static/            # CSS (light/dark), JavaScript, charts
└── tests/                 # engine, AI and app tests
```

## 🛠 Tech stack

| Layer | Technology |
|---|---|
| Backend | Python, Flask |
| Charts | Chart.js
| Database | SQLite |
| Frontend | HTML (Jinja), CSS, JavaScript, Chart.js |
| AI | Anthropic Claude API (tool use) |
| Testing | pytest (64 tests) |
| Version control | Git and GitHub |

---

## 🗺 Roadmap

- [x] Web app with login and four sector dashboards
- [x] Analysis engine: anomalies, forecast, recommendations with ROI
- [x] AI assistant with 9 tools and offline mode
- [x] What-if simulator and printable reports
- [x] Automated tests that run on every push with GitHub Actions
- [ ] Connect and test the live Claude API
- [ ] Real data from our own hostel (bills, room survey, sub-meters)
- [ ] **Bill scan:** upload a photo of an electricity bill; AI reads the state, units and tariff
- [ ] **Appliance scan:** photograph an appliance label; AI reads watts and star rating
- [ ] **Weather-aware what-if:** use temperature forecasts to predict AC and heating costs
- [ ] Hostel features: survey import, floor leaderboard, waste reporting
- [ ] Online deployment

---

## 👥 Team

| Name | Role |
|---|---|
| **Mehr Mahajan** | Developer & presenter |
| **Mansehajpreet Kaur** | Developer & presenter |

> Built as a college project, 2026. The demo account uses sample data.
