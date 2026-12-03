"""Place resolver (V2): the traveler types a city, country, airport code or airport name - code turns it into a metro
code + airports BEFORE any agent runs. V1 took the first 3 letters ("Rome" -> "ROM" by luck, "Barcelona" -> "BAR",
wrong) and left the agents to ask for an airport code.

  1. built-in table of common destinations (free, instant, no model)
  2. not in the table + a live engine -> one small Haiku call (~$0.001) that returns JSON, validated by code
  3. still unknown -> ask the traveler, with the closest names from the table as suggestions (no guessing)
"""
import difflib
import json
import re

# metro/city code -> (city, country, [airports], aliases). Codes are IATA metro codes where one exists.
TABLE = {
    "TLV": ("Tel Aviv", "Israel", ["TLV"], ["tel aviv", "tel-aviv", "tel aviv-yafo", "ben gurion", "israel", "תל אביב", "נתב\"ג"]),
    "ETM": ("Eilat", "Israel", ["ETM"], ["eilat", "ramon", "אילת"]),
    "ATH": ("Athens", "Greece", ["ATH"], ["athens", "athina", "athen", "אתונה"]),
    "SKG": ("Thessaloniki", "Greece", ["SKG"], ["thessaloniki", "saloniki", "סלוניקי"]),
    "HER": ("Heraklion (Crete)", "Greece", ["HER"], ["heraklion", "crete", "כרתים"]),
    "RHO": ("Rhodes", "Greece", ["RHO"], ["rhodes", "rodos", "רודוס"]),
    "LCA": ("Larnaca", "Cyprus", ["LCA"], ["larnaca", "cyprus", "קפריסין", "לרנקה"]),
    "PFO": ("Paphos", "Cyprus", ["PFO"], ["paphos", "pafos", "פאפוס"]),
    "ROM": ("Rome", "Italy", ["FCO", "CIA"], ["rome", "roma", "fiumicino", "ciampino", "רומא"]),
    "MIL": ("Milan", "Italy", ["MXP", "LIN", "BGY"], ["milan", "milano", "malpensa", "linate", "bergamo", "מילאנו"]),
    "VCE": ("Venice", "Italy", ["VCE", "TSF"], ["venice", "venezia", "ונציה"]),
    "NAP": ("Naples", "Italy", ["NAP"], ["naples", "napoli", "נאפולי"]),
    "FLR": ("Florence", "Italy", ["FLR", "PSA"], ["florence", "firenze", "pisa", "פירנצה"]),
    "PAR": ("Paris", "France", ["CDG", "ORY"], ["paris", "charles de gaulle", "orly", "פריז"]),
    "NCE": ("Nice", "France", ["NCE"], ["nice", "ניס"]),
    "LON": ("London", "United Kingdom", ["LHR", "LGW", "STN", "LTN"], ["london", "heathrow", "gatwick", "stansted", "luton", "לונדון"]),
    "BER": ("Berlin", "Germany", ["BER"], ["berlin", "ברלין"]),
    "MUC": ("Munich", "Germany", ["MUC"], ["munich", "munchen", "münchen", "מינכן"]),
    "FRA": ("Frankfurt", "Germany", ["FRA"], ["frankfurt", "פרנקפורט"]),
    "AMS": ("Amsterdam", "Netherlands", ["AMS"], ["amsterdam", "schiphol", "אמסטרדם"]),
    "BRU": ("Brussels", "Belgium", ["BRU"], ["brussels", "bruxelles", "בריסל"]),
    "BCN": ("Barcelona", "Spain", ["BCN"], ["barcelona", "ברצלונה"]),
    "MAD": ("Madrid", "Spain", ["MAD"], ["madrid", "מדריד"]),
    "LIS": ("Lisbon", "Portugal", ["LIS"], ["lisbon", "lisboa", "ליסבון"]),
    "VIE": ("Vienna", "Austria", ["VIE"], ["vienna", "wien", "וינה"]),
    "PRG": ("Prague", "Czechia", ["PRG"], ["prague", "praha", "פראג"]),
    "BUD": ("Budapest", "Hungary", ["BUD"], ["budapest", "בודפשט"]),
    "WAW": ("Warsaw", "Poland", ["WAW"], ["warsaw", "warszawa", "ורשה"]),
    "KRK": ("Krakow", "Poland", ["KRK"], ["krakow", "kraków", "cracow", "קרקוב"]),
    "OTP": ("Bucharest", "Romania", ["OTP"], ["bucharest", "bucuresti", "בוקרשט"]),
    "SOF": ("Sofia", "Bulgaria", ["SOF"], ["sofia", "סופיה"]),
    "IST": ("Istanbul", "Turkey", ["IST", "SAW"], ["istanbul", "איסטנבול"]),
    "TBS": ("Tbilisi", "Georgia", ["TBS"], ["tbilisi", "טביליסי"]),
    "BTS": ("Bratislava", "Slovakia", ["BTS"], ["bratislava", "ברטיסלבה"]),
    "ZRH": ("Zurich", "Switzerland", ["ZRH"], ["zurich", "zürich", "ציריך"]),
    "GVA": ("Geneva", "Switzerland", ["GVA"], ["geneva", "genève", "ז'נבה"]),
    "CPH": ("Copenhagen", "Denmark", ["CPH"], ["copenhagen", "קופנהגן"]),
    "DUB": ("Dublin", "Ireland", ["DUB"], ["dublin", "דבלין"]),
    "DXB": ("Dubai", "United Arab Emirates", ["DXB", "DWC"], ["dubai", "דובאי"]),
    "AUH": ("Abu Dhabi", "United Arab Emirates", ["AUH"], ["abu dhabi", "אבו דאבי"]),
    "NYC": ("New York", "United States", ["JFK", "EWR", "LGA"], ["new york", "nyc", "manhattan", "ניו יורק"]),
    "BKK": ("Bangkok", "Thailand", ["BKK", "DMK"], ["bangkok", "בנגקוק"]),
}
_ALIAS = {}
for _code, (_city, _country, _aps, _al) in TABLE.items():
    for a in [_city.lower(), _code.lower()] + [x.lower() for x in _al]:
        _ALIAS.setdefault(a, _code)
    for ap in _aps:
        _ALIAS.setdefault(ap.lower(), _code)


def _entry(code, how):
    city, country, aps, _ = TABLE[code]
    return {"code": code, "city": city, "country": country, "airports": aps, "resolved_by": how}


def resolve(text, engine="demo", llm=None):
    """Return {"code","city","country","airports","resolved_by","input"} or {"error","suggestions","input"}."""
    raw = str(text or "").strip()
    key = re.sub(r"\s+", " ", raw.lower()).strip(" .,")
    key = re.sub(r"\s*\((?:[a-z]{3})\)$", "", key)           # "Rome (FCO)" -> "rome"
    if not key:
        return {"input": raw, "error": "empty"}
    hit = _ALIAS.get(key) or _ALIAS.get(key.split(",")[0].strip())
    if hit:
        return {**_entry(hit, "table"), "input": raw}
    if engine != "demo" and llm:
        got = llm(raw)
        if got:
            return {**got, "input": raw, "resolved_by": "model"}
    sugg = difflib.get_close_matches(key, list(_ALIAS), n=6, cutoff=0.6)
    names = []
    for s in sugg:
        c = TABLE[_ALIAS[s]][0]
        if c not in names:
            names.append(c)
    return {"input": raw, "error": f"'{raw}' is not a place I know", "suggestions": names[:3]}


def llm_resolver(client_factory, model="claude-haiku-5-5"):
    """One small model call: place text -> metro code + airports. Code validates the shape; nothing is trusted blindly."""
    def ask(text):
        try:
            client = client_factory()
            msg = client.messages.create(
                model=model, max_tokens=300,
                messages=[{"role": "user", "content": (
                    "Resolve this travel place to the airport(s) a traveler would fly into. Reply with ONLY JSON: "
                    '{"code":"IATA metro or main airport code","city":"","country":"","airports":["IATA",...]} '
                    'or {"unknown":true} if it is not a real place with an airport within ~150 km.\n'
                    f"Place: {text!r}")}])
            t = "".join(b.text for b in msg.content if b.type == "text")
            d = json.loads(t[t.find("{"):t.rfind("}") + 1])
            ok = (isinstance(d.get("code"), str) and re.fullmatch(r"[A-Z]{3}", d["code"]) and isinstance(d.get("airports"), list)
                  and d["airports"] and all(isinstance(a, str) and re.fullmatch(r"[A-Z]{3}", a) for a in d["airports"]))
            if d.get("unknown") or not ok:
                return None
            usage = msg.usage
            return {"code": d["code"], "city": str(d.get("city") or text), "country": str(d.get("country") or ""),
                    "airports": d["airports"][:4], "usage": {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}}
        except Exception:
            return None
    return ask


def metro_of(code_or_city):
    """For the connectors: any airport, metro code or name -> metro code ("FCO" -> "ROM", "athens" -> "ATH")."""
    r = resolve(code_or_city)
    return r.get("code") or str(code_or_city or "").strip().upper()[:3]
