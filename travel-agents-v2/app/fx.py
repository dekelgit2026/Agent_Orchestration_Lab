"""Official exchange rates for converting web prices (Tier 2). Deterministic: fetched by the orchestrator, not the model.
Source: Bank of Israel representative rates (public API, no key). Cached for 1 hour. Returns None if unreachable,
in which case agents must leave foreign-currency prices as unknown."""
import json
import time
import urllib.request
from datetime import datetime, timezone

URL = "https://boi.org.il/PublicApi/GetExchangeRates"
_cache = {"t": 0, "data": None}


def get_rates(base="ILS"):
    if _cache["data"] and time.time() - _cache["t"] < 3600:
        data = _cache["data"]
    else:
        try:
            req = urllib.request.Request(URL, headers={"User-Agent": "travel-agents-lab/0.1"})
            raw = json.load(urllib.request.urlopen(req, timeout=10))
            to_ils = {x["key"]: x["currentExchangeRate"] / (x.get("unit") or 1)
                      for x in raw.get("exchangeRates", []) if x.get("currentExchangeRate")}
            to_ils["ILS"] = 1.0
            last = max((x.get("lastUpdate") or "" for x in raw.get("exchangeRates", [])), default="")
            data = {"to_ils": to_ils, "rate_date": last[:10]}
            _cache.update(t=time.time(), data=data)
        except Exception:
            return None
    to_ils = data["to_ils"]
    if base not in to_ils:
        return None
    # rate = how many <base> units one unit of <currency> is worth
    rates = {c: round(v / to_ils[base], 4) for c, v in to_ils.items() if c in ("USD", "EUR", "GBP", "ILS") and c != base}
    return {"base": base, "rates": rates, "source": "Bank of Israel representative rates", "url": URL,
            "rate_date": data["rate_date"], "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
