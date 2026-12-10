"""Device categories: how to recognise them, sensible usage limits and upgrade options.

Names are matched on whole words, so "Washing Machine" is never mistaken for an AC
and "Vacuum" never matches "ac".
"""

import re

CATEGORIES = {
    "ac": {"label": "Air conditioner", "icon": "❄️",
           "keywords": ["ac", "air conditioner", "aircon", "split ac", "window ac", "hvac"],
           "max_hours": 10, "always_on": False,
           "tip": "Set the AC to 24–26 °C, use a timer and clean filters monthly."},
    "chiller": {"label": "Chiller / central cooling", "icon": "🧊",
                "keywords": ["chiller", "cooling tower", "ahu"],
                "max_hours": 16, "always_on": False,
                "tip": "Raise chilled-water setpoint by 1 °C and clean condenser tubes."},
    "fan": {"label": "Fan", "icon": "🌀",
            "keywords": ["fan", "ceiling fan", "exhaust fan", "table fan"],
            "max_hours": 16, "always_on": False,
            "tip": "Switch to BLDC fans — they use about 60% less power."},
    "lighting": {"label": "Lighting", "icon": "💡",
                 "keywords": ["light", "lights", "bulb", "bulbs", "tube", "tubelight", "lamp", "led", "cfl",
                              "lighting", "street light", "high bay"],
                 "max_hours": 12, "always_on": False,
                 "tip": "Use LEDs everywhere and add motion sensors in corridors and washrooms."},
    "tv": {"label": "TV / entertainment", "icon": "📺",
           "keywords": ["tv", "television", "set top box", "settop", "speaker", "projector"],
           "max_hours": 8, "always_on": False,
           "tip": "Switch off at the plug — standby can be 5–10% of TV energy."},
    "fridge": {"label": "Refrigeration", "icon": "🧊",
               "keywords": ["fridge", "refrigerator", "freezer", "deep freezer", "cold room", "minibar", "mini bar", "mini bars", "water cooler"],
               "max_hours": 24, "always_on": True,
               "tip": "Keep 10 cm gap from walls, check door seals, avoid overfilling."},
    "water_heater": {"label": "Water heater", "icon": "🚿",
                     "keywords": ["geyser", "water heater", "boiler", "heat pump"],
                     "max_hours": 3, "always_on": False,
                     "tip": "Use a timer and set 50–55 °C; consider solar or heat-pump water heating."},
    "heater": {"label": "Room heater", "icon": "🔥",
               "keywords": ["heater", "room heater", "radiator", "blower"],
               "max_hours": 6, "always_on": False,
               "tip": "Heat only occupied rooms and close doors and windows."},
    "kitchen": {"label": "Kitchen appliance", "icon": "🍳",
                "keywords": ["microwave", "oven", "induction", "kettle", "toaster", "mixer", "grinder",
                             "dishwasher", "coffee machine", "cooktop", "kitchen"],
                "max_hours": 4, "always_on": False,
                "tip": "Cook in batches and keep lids on; descale kettles and coffee machines."},
    "laundry": {"label": "Laundry", "icon": "🧺",
                "keywords": ["washing machine", "washer", "dryer", "laundry", "iron", "clothes iron"],
                "max_hours": 4, "always_on": False,
                "tip": "Run full loads, wash cold and iron clothes in one batch."},
    "network": {"label": "Network & security", "icon": "📶",
                "keywords": ["router", "wifi", "wi fi", "modem", "cctv", "camera", "access point", "network"],
                "max_hours": 24, "always_on": True,
                "tip": "Fine to leave on, but use one efficient router instead of several old ones."},
    "computer": {"label": "Computers & IT", "icon": "💻",
                 "keywords": ["computer", "pc", "laptop", "desktop", "monitor", "server",
                              "printer", "charger", "ups"],
                 "max_hours": 14, "always_on": False,
                 "tip": "Enable sleep mode and switch off monitors and printers after hours."},
    "pump": {"label": "Pump", "icon": "💧",
             "keywords": ["pump", "water pump", "motor pump", "borewell", "submersible"],
             "max_hours": 6, "always_on": False,
             "tip": "Fit a VFD or float switch so the pump stops when the tank is full."},
    "lift": {"label": "Lift / elevator", "icon": "🛗",
             "keywords": ["lift", "elevator", "escalator"],
             "max_hours": 18, "always_on": False,
             "tip": "Use regenerative drives and put lifts in sleep mode at night."},
    "motor": {"label": "Motor / drive", "icon": "⚙️",
              "keywords": ["motor", "conveyor", "drive", "spindle", "mixer motor", "blower motor",
                           "extruder", "crusher", "mill", "lathe", "cnc", "press", "hydraulic press", "press machine", "machine"],
              "max_hours": 20, "always_on": False,
              "tip": "Fit VFDs on variable loads and replace old motors with IE3/IE4 ones."},
    "compressor": {"label": "Air compressor", "icon": "🌬️",
                   "keywords": ["compressor", "air compressor"],
                   "max_hours": 20, "always_on": False,
                   "tip": "Fix air leaks (often 20–30% waste) and lower discharge pressure."},
    "furnace": {"label": "Furnace / oven", "icon": "🏭",
                "keywords": ["furnace", "kiln", "induction furnace", "heat treatment", "dryer oven",
                             "injection moulding", "injection molding", "welding", "welder"],
                "max_hours": 20, "always_on": False,
                "tip": "Insulate hot surfaces, recover waste heat and avoid idle running."},
    "other": {"label": "Other", "icon": "🔌", "keywords": [],
              "max_hours": 12, "always_on": False,
              "tip": "Switch it off when not in use and prefer 5-star rated equipment."},
}

# Upgrade options used by the recommendation engine.
#   factor: new energy / old energy;  cost: rough cost per unit (₹);  applies: test on the device
UPGRADES = {
    "ac": {"action": "Replace with a 5-star inverter AC", "factor": 0.65, "cost": 42000,
           "applies": lambda d: (d.get("star") or 3) <= 3},
    "lighting": {"action": "Switch to LED", "factor": None, "new_watts": 9, "cost": 120,
                 "applies": lambda d: d["watts"] > 15},
    "fan": {"action": "Replace with BLDC fans", "factor": None, "new_watts": 28, "cost": 3200,
            "applies": lambda d: d["watts"] >= 55},
    "fridge": {"action": "Replace with a 5-star inverter fridge", "factor": 0.6, "cost": 30000,
               "applies": lambda d: (d.get("star") or 3) <= 2},
    "water_heater": {"action": "Add a timer / move to heat-pump water heating", "factor": 0.7,
                     "cost": 2500, "applies": lambda d: True},
    "motor": {"action": "Fit a variable frequency drive (VFD)", "factor": 0.8, "cost": 60000,
              "applies": lambda d: d["watts"] >= 3000},
    "pump": {"action": "Fit a VFD / auto cut-off", "factor": 0.75, "cost": 15000,
             "applies": lambda d: d["watts"] >= 700},
    "compressor": {"action": "Fix air leaks and lower discharge pressure", "factor": 0.82, "cost": 25000,
                   "applies": lambda d: True},
    "chiller": {"action": "Raise chilled-water setpoint and clean condensers", "factor": 0.88, "cost": 20000,
                "applies": lambda d: True},
    "furnace": {"action": "Improve insulation and cut idle running", "factor": 0.88, "cost": 80000,
                "applies": lambda d: d["watts"] >= 10000},
}

SECTOR_DEFAULT_CATEGORIES = {
    "home": ["ac", "fan", "lighting", "tv", "fridge", "water_heater", "kitchen", "laundry", "computer", "pump"],
    "hospitality": ["ac", "lighting", "fridge", "water_heater", "tv", "kitchen", "laundry", "lift", "pump", "chiller"],
    "hostel": ["fan", "lighting", "ac", "water_heater", "computer", "laundry", "kitchen", "pump", "fridge"],
    "industry": ["motor", "compressor", "furnace", "pump", "lighting", "chiller", "ac", "computer", "fan"],
}


def _words(text):
    """Name as ' word word ' plus a singular form, so 'Room ACs' and 'Tube lights' still match."""
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    singular = [t[:-1] if t.endswith("s") and len(t) > 2 else t for t in tokens]
    return f" {' '.join(tokens)} | {' '.join(singular)} "


def detect_category(name):
    """Best category for a device name, matching whole words / phrases (longest keyword wins)."""
    words = _words(name)
    best, best_len = "other", 0
    for key, cat in CATEGORIES.items():
        for kw in cat["keywords"]:
            if f" {kw} " in words and len(kw) > best_len:
                best, best_len = key, len(kw)
    return best


# Commercial buildings legitimately run some equipment much longer than a home would.
SECTOR_MAX_HOURS = {
    "hospitality": {"kitchen": 14, "laundry": 10, "water_heater": 10, "lift": 20, "computer": 24, "lighting": 14},
    "hostel": {"kitchen": 10, "laundry": 8, "computer": 16},
    "industry": {"lighting": 18, "ac": 12, "chiller": 20, "computer": 16, "pump": 16},
}


def category_info(key):
    return CATEGORIES.get(key, CATEGORIES["other"])


def max_hours(category, sector):
    """Normal maximum running hours per day for a category in a given sector."""
    return SECTOR_MAX_HOURS.get(sector, {}).get(category, category_info(category)["max_hours"])
