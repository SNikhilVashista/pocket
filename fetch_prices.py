"""Public market prices for the phone dashboard. Runs hourly in GitHub Actions (and works locally).

Writes prices.json with ONLY public market data: a basket of popular tickers (so it doesn't reveal
which ones you hold), gold, silver and USD→INR. No amounts, accounts or anything personal.
Standard library only, so the GitHub runner needs no installs.
    python pipeline/site_prices.py prices.json
"""
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone

TICKERS = ["MU", "SNDK", "NVDA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "AMD", "INTC", "AVGO", "QCOM",
           "SPY", "QQQ", "VOO", "VTI", "BRK-B", "JPM", "V"]
EXTRA = {"GC=F": "gold_usd_oz", "SI=F": "silver_usd_oz", "INR=X": "usd_inr"}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def get(url, as_json=True):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
        b = r.read().decode("utf-8", "replace")
    return json.loads(b) if as_json else b


def yahoo(sym):
    m = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1d&interval=1d")["chart"]["result"][0]["meta"]
    return {"price": round(float(m["regularMarketPrice"]), 4), "prev_close": m.get("chartPreviousClose") or m.get("previousClose"),
            "time": datetime.fromtimestamp(m["regularMarketTime"], timezone.utc).isoformat(timespec="minutes")}


def ibja():
    """India Bullion & Jewellers Association benchmark rates, ₹ per 10 g (gold) / per kg (silver)."""
    h = get("https://ibjarates.com/", as_json=False)
    pick = lambda k: (re.search(r'id="%s"[^>]*>\s*([\d,]+)' % k, h) or [None, None])[1]
    out = {}
    for name, lbl in [("gold_999_10g", "Gold999"), ("gold_995_10g", "Gold995"), ("gold_916_10g", "Gold916"), ("silver_999_kg", "Silver999")]:
        v = pick(f"lbl{lbl}_PM") or pick(f"lbl{lbl}_AM")
        if v:
            out[name] = float(v.replace(",", ""))
    out["session"] = "PM" if pick("lblGold999_PM") else "AM"
    if "gold_999_10g" not in out:   # weekend/holiday layout: last rates shown per gram
        for name, lbl in [("gold_999_10g", "999"), ("gold_995_10g", "995"), ("gold_916_10g", "916")]:
            v = pick(f"GoldRatesCompare{lbl}")
            if v:
                out[name] = float(v.replace(",", "")) * 10
        out["session"] = "last close"
    return out


def build(prev=None):
    data = {"updated": datetime.now(timezone.utc).isoformat(timespec="minutes"), "stocks": {}, "fx": {}, "metals": {}}
    for t in TICKERS:
        try:
            data["stocks"][t] = yahoo(t)
        except Exception:
            pass
    for sym, key in EXTRA.items():
        try:
            q = yahoo(sym)
            (data["fx"] if key == "usd_inr" else data["metals"])[key] = q
        except Exception:
            pass
    try:
        data["metals"]["ibja"] = ibja()
    except Exception:
        pass
    # keep the last good value of anything that failed this time (marked stale)
    prev = prev or {}
    pi, ci = (prev.get("metals") or {}).get("ibja") or {}, data["metals"].get("ibja") or {}
    if "gold_999_10g" not in ci and "gold_999_10g" in pi:
        data["metals"]["ibja"] = {**pi, "stale_since": pi.get("stale_since") or prev.get("updated")}
    for grp in ("stocks", "fx"):
        for k, v in (prev.get(grp) or {}).items():
            data[grp].setdefault(k, v)
    # spot-based estimate of India 24K per 10 g (international price × ₹/$ + 6% import duty), as a fallback
    g, fx = data["metals"].get("gold_usd_oz"), data["fx"].get("usd_inr")
    if g and fx:
        data["metals"]["gold_24k_10g_est_inr"] = round(g["price"] * fx["price"] / 31.1035 * 10 * 1.06)
    return data


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "prices.json"
    try:
        prev = json.load(open(out, encoding="utf-8"))
    except Exception:
        prev = None
    d = build(prev)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(d, fh, separators=(",", ":"))
    print(f"{len(d['stocks'])} stocks, fx={bool(d['fx'])}, metals={list(d['metals'])}")
