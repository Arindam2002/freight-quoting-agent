"""Reference data: places with the names people actually write for them, and the goods
the generator ships. All of it is public knowledge (UN/LOCODEs) or invented."""

from __future__ import annotations

# UN/LOCODE -> names seen in emails. The first name is the plain city name.
PLACES: dict[str, list[str]] = {
    "CNSHA": ["Shanghai", "Port of Shanghai", "SHA"],
    "CNNGB": ["Ningbo", "Ningbo-Zhoushan"],
    "CNYTN": ["Yantian", "Shenzhen (Yantian)"],
    "SGSIN": ["Singapore"],
    "VNSGN": ["Ho Chi Minh City", "HCMC", "Saigon"],
    "INNSA": ["Nhava Sheva", "JNPT", "Nhava Sheva (Mumbai)"],
    "INMAA": ["Chennai"],
    "KRPUS": ["Busan", "Pusan"],
    "USNYC": ["New York", "NYC"],
    "USLAX": ["Los Angeles", "LA/Long Beach"],
    "SEGOT": ["Gothenburg", "Göteborg", "GOT"],
    "SESTO": ["Stockholm"],
    "DEHAM": ["Hamburg"],
    "NLRTM": ["Rotterdam"],
    "BEANR": ["Antwerp", "Antwerpen"],
    "GBFXT": ["Felixstowe"],
    "NOOSL": ["Oslo"],
    "PLGDN": ["Gdansk", "Gdańsk"],
    "FIHEL": ["Helsinki"],
    "DKAAR": ["Aarhus"],
}

ASIA_US = ["CNSHA", "CNNGB", "CNYTN", "SGSIN", "VNSGN", "INNSA", "INMAA", "KRPUS", "USNYC", "USLAX"]
NORTH_EUROPE = ["SEGOT", "SESTO", "DEHAM", "NLRTM", "BEANR", "GBFXT", "NOOSL", "PLGDN", "FIHEL", "DKAAR"]
ROAD_LANES = [
    ("SEGOT", "DEHAM"), ("DEHAM", "SEGOT"), ("NLRTM", "SESTO"), ("PLGDN", "SEGOT"),
    ("SEGOT", "NOOSL"), ("DKAAR", "SESTO"), ("BEANR", "SEGOT"), ("SESTO", "FIHEL"),
]

# (description, special handling flag or None)
COMMODITIES: list[tuple[str, str | None]] = [
    ("office chairs", None),
    ("cotton t-shirts", None),
    ("bicycle parts", None),
    ("ceramic tiles", None),
    ("LED lamps", None),
    ("auto spare parts", None),
    ("flat-pack furniture", None),
    ("kitchen appliances", None),
    ("lithium-ion batteries", "dangerous_goods"),
    ("paint and coatings", "dangerous_goods"),
    ("frozen salmon", "reefer"),
    ("fresh berries", "reefer"),
    ("industrial transformer", "oversized"),
]

COMMODITIES_SV: dict[str, str] = {
    "office chairs": "kontorsstolar",
    "cotton t-shirts": "t-shirts i bomull",
    "bicycle parts": "cykeldelar",
    "ceramic tiles": "keramiska plattor",
    "LED lamps": "LED-lampor",
    "auto spare parts": "bildelar",
    "flat-pack furniture": "platta möbler",
    "kitchen appliances": "köksapparater",
    "lithium-ion batteries": "litiumjonbatterier",
    "paint and coatings": "färg och lack",
    "frozen salmon": "fryst lax",
    "fresh berries": "färska bär",
    "industrial transformer": "industritransformator",
}
