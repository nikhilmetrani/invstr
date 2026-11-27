"""Yahoo data around a stock for the stock page: company facts, analysts, news, related
stocks. Each fetcher raises on failure; the parsers are pure so tests can feed them rows."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from typing import Any

from invstr.data.types import SymbolRef
from invstr.data.yahoo import _SEARCH_EXCHANGES, yahoo_symbol

TIMEOUT = 10
NEWS_DAYS = 7
NEWS_MAX = 8
RELATED_MAX = 5
_BUCKETS = ("strong_buy", "buy", "hold", "sell", "strong_sell")
_YAHOO_BUCKETS = ("strongBuy", "buy", "hold", "sell", "strongSell")
_ACTIONS = {"up", "down", "main", "init", "reit"}


def _ticker(sym):
    import yfinance as yf

    return yf.Ticker(yahoo_symbol(SymbolRef(sym.ticker, sym.currency, sym.exchange)))


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def _text(v) -> str | None:
    return v.strip() if isinstance(v, str) and v.strip() else None


def consensus(mean: float | None) -> str | None:
    if mean is None:
        return None
    for limit, label in ((1.5, "Strong buy"), (2.5, "Buy"), (3.5, "Hold"), (4.5, "Sell")):
        if mean <= limit:
            return label
    return "Strong sell"


def _iso_date(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        d = _num(v)
        return None if d is None else datetime.fromtimestamp(d, UTC).date().isoformat()
    if hasattr(v, "date") and not isinstance(v, date | str):
        v = v.date()
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str) and len(v) >= 10:
        return v[:10]
    return None


def company_from(info: dict, next_earnings: Any = None) -> dict:
    info = info or {}
    employees = _num(info.get("fullTimeEmployees"))
    return {
        "sector": _text(info.get("sector")),
        "industry": _text(info.get("industry")),
        "market_cap": _num(info.get("marketCap")),
        "pe": _num(info.get("trailingPE")),
        "dividend_yield": _num(info.get("dividendYield")),
        "next_earnings": _iso_date(next_earnings),
        "employees": None if employees is None else int(employees),
        "website": _text(info.get("website")),
        "description": _text(info.get("longBusinessSummary")),
    }


def _next_earnings(t, info: dict, today: date):
    """First upcoming earnings date from the calendar, else the info timestamp."""
    try:
        cal = t.calendar
        dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
        for d in dates or []:
            iso = _iso_date(d)
            if iso and iso >= today.isoformat():
                return iso
    except Exception:  # noqa: BLE001, S110
        pass
    ts = info.get("earningsTimestamp") or info.get("earningsTimestampStart")
    iso = _iso_date(ts)
    return iso if iso and iso >= today.isoformat() else None


def fetch_company(sym, today: date | None = None) -> dict:
    t = _ticker(sym)
    info = t.info
    if not isinstance(info, dict) or not info:
        raise RuntimeError("yahoo: no company info")
    return company_from(info, _next_earnings(t, info, today or date.today()))


def analysts_from(buckets_row: dict | None, targets: dict | None, changes: list[dict],
                  mean_hint: float | None = None) -> dict:
    row = buckets_row or {}
    buckets = {k: int(_num(row.get(y)) or 0) for k, y in zip(_BUCKETS, _YAHOO_BUCKETS, strict=True)}
    count = sum(buckets.values())
    mean = None
    if count:
        mean = round(sum(w * buckets[k] for w, k in enumerate(_BUCKETS, 1)) / count, 2)
    elif mean_hint is not None:
        mean = mean_hint
    target = None
    if targets:
        low, avg, high = (_num(targets.get(k)) for k in ("low", "mean", "high"))
        if avg is not None or low is not None or high is not None:
            target = {"low": low, "mean": avg, "high": high}
    return {"count": count, "mean": mean, "consensus": consensus(mean), "buckets": buckets,
            "target": target, "changes": changes[:3]}


def _changes_from(df) -> list[dict]:
    out: list[dict] = []
    if df is None or len(df) == 0:
        return out
    for idx, r in df.sort_index(ascending=False).head(3).iterrows():
        action = str(r.get("Action") or "").lower()
        out.append({
            "firm": _text(r.get("Firm")) or "",
            "action": action if action in _ACTIONS else "main",
            "from_grade": _text(r.get("FromGrade")),
            "to_grade": _text(r.get("ToGrade")),
            "date": _iso_date(idx),
        })
    return out


def fetch_analysts(sym) -> dict:
    t = _ticker(sym)
    summary = t.recommendations_summary
    row = None
    if summary is not None and len(summary):
        cur = summary[summary["period"] == "0m"] if "period" in summary else summary.head(1)
        row = (cur if len(cur) else summary).iloc[0].to_dict()
    try:
        targets = t.analyst_price_targets
    except Exception:  # noqa: BLE001
        targets = None
    try:
        changes = _changes_from(t.upgrades_downgrades)
    except Exception:  # noqa: BLE001
        changes = []
    if row is None and not targets and not changes:
        raise RuntimeError("yahoo: no analyst data")
    return analysts_from(row, targets if isinstance(targets, dict) else None, changes)


def news_from(items: list | None, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=NEWS_DAYS)
    out = []
    for it in items or []:
        c = it.get("content") if isinstance(it, dict) and "content" in it else it
        if not isinstance(c, dict):
            continue
        title = _text(c.get("title"))
        url = None
        for key in ("canonicalUrl", "clickThroughUrl"):
            u = c.get(key)
            url = url or (u.get("url") if isinstance(u, dict) else None)
        url = url or c.get("link")
        pub = c.get("pubDate") or c.get("displayTime")
        try:
            when = datetime.fromisoformat(str(pub))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        if not title or not isinstance(url, str) or not url.startswith(("http://", "https://")):
            continue
        if when < cutoff:
            continue
        prov = c.get("provider")
        publisher = (prov.get("displayName") if isinstance(prov, dict) else None) \
            or c.get("publisher") or ""
        out.append({"title": title, "publisher": publisher, "url": url,
                    "published_at": when.astimezone(UTC).isoformat().replace("+00:00", "Z")})
    out.sort(key=lambda n: n["published_at"], reverse=True)
    return out[:NEWS_MAX]


def fetch_news(sym) -> list[dict]:
    return news_from(_ticker(sym).get_news(count=30))


def related_refs(payload: Any, exclude: str | None = None) -> list[dict]:
    """Yahoo recommendationsbysymbol JSON -> [{ticker, currency, exchange, yahoo}] for US and
    TSX symbols; anything else (and any unexpected shape) is dropped."""
    try:
        recs = payload["finance"]["result"][0]["recommendedSymbols"]
    except (KeyError, IndexError, TypeError):
        return []
    out = []
    for r in recs if isinstance(recs, list) else []:
        s = r.get("symbol") if isinstance(r, dict) else None
        if not isinstance(s, str) or not s or s == exclude:
            continue
        if s.endswith(".TO"):
            out.append({"ticker": s[:-3].replace("-", "."), "currency": "CAD", "exchange": "TSE",
                        "yahoo": s, "slug": s})
        elif "." not in s and "=" not in s and "^" not in s:
            out.append({"ticker": s.replace("-", " "), "currency": "USD", "exchange": _SEARCH_EXCHANGES.get(
                            str(r.get("exchange") or r.get("quoteType") or ""), ("", ""))[1],
                        "yahoo": s, "slug": s})
    return out[:RELATED_MAX]


def _fetch_recommendations(ysym: str) -> Any:
    import requests

    try:
        r = requests.get(
            f"https://query2.finance.yahoo.com/v6/finance/recommendationsbysymbol/{ysym}",
            headers={"User-Agent": "Mozilla/5.0"}, timeout=TIMEOUT)
        if r.status_code != 200:
            return None
        return r.json()
    except Exception:  # noqa: BLE001
        return None


def closes_from(df, yahoos: list[str]) -> dict[str, list[float]]:
    """Closes per Yahoo symbol from a (Ticker, Price) MultiIndex frame; a missing or broken
    column only loses that ticker."""
    out: dict[str, list[float]] = {}
    if df is None:
        return out
    for y in yahoos:
        try:
            out[y] = [float(v) for v in df[y]["Close"].dropna().tolist()]
        except Exception:  # noqa: BLE001, S112
            continue
    return out


def fetch_related(sym) -> list[dict]:
    import yfinance as yf

    own = yahoo_symbol(SymbolRef(sym.ticker, sym.currency, sym.exchange))
    refs = related_refs(_fetch_recommendations(own), exclude=own)
    if not refs:
        return []
    try:
        df = yf.download([r["yahoo"] for r in refs], period="1mo", interval="1d",
                         auto_adjust=True, progress=False, group_by="ticker", threads=False,
                         timeout=TIMEOUT, multi_level_index=True)
    except Exception:  # noqa: BLE001
        df = None
    closes = closes_from(df, [r["yahoo"] for r in refs])
    out = []
    for r in refs:
        spark = [round(v, 4) for v in closes.get(r["yahoo"], [])]
        price = spark[-1] if spark else None
        change = round((spark[-1] / spark[-2] - 1) * 100, 2) \
            if len(spark) > 1 and spark[-2] else None
        out.append({"ticker": r["ticker"], "currency": r["currency"], "exchange": r["exchange"],
                    "name": "", "price": price, "change_pct": change, "spark": spark})
    return out
