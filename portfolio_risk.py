#!/usr/bin/env python3
"""
portfolio_risk.py - position sizing calculator and rule checker.

Standard library only. Requires Python 3.11+ (uses tomllib).

Usage:
    python portfolio_risk.py init      # write example input files to the current folder
    python portfolio_risk.py report    # read the input files and print the report

Input files (created by `init`, then edited by you):
    config.toml   position, FX rate, your limits, your add/exit rules
    accounts.csv  every investment account and its value in CAD
    funds.csv     funds that hold the stock indirectly, with the stock's weight
    prices.csv    daily price bars (date,open,high,low,close,volume), oldest first

This tool checks rules that YOU define. It does not predict prices and
its output is not investment advice.
"""

import argparse
import csv
import math
import sys
import tomllib
from pathlib import Path

# --------------------------------------------------------------------------
# Example input files written by `init`
# --------------------------------------------------------------------------

EXAMPLE_CONFIG = """\
# EXAMPLE VALUES - replace every number with your own.

[position]
ticker = "NVDA"
shares = 100
cost_per_share = 152.00        # in the stock's quote currency
current_price = 125.53         # used only if prices.csv is missing
exit_price = 75.00             # hard exit, no qualifiers
currency = "USD"               # "USD" or "CAD"
account_type = "non-registered"  # TFSA, RRSP, FHSA, or non-registered

[fx]
usd_cad = 1.40                 # PLACEHOLDER - set to today's rate

[limits]
risk_pct = 2.0                 # max % of portfolio you accept losing on this stock
concentration_pct = 10.0       # max % of portfolio in this stock (direct + indirect)

[add_rules]
no_new_low_days = 15           # trading days since the lowest low in prices.csv
max_avg_volume_5d = 90000000   # 5-day average volume must be below this (0 disables)
min_close = 0                  # last close must be above this (0 disables)
manual_require = "any"         # "any", "all", or "none" of the manual flags below

[add_rules.manual]             # flip to true yourself when the event happens
probe_scope_disclosed = false
permanent_ceo_named = false
clean_audited_annual_report = false

[exit_rules.manual]            # any one of these = thesis exit, at any price
restatement_announced = false
auditor_resigned = false
formal_enforcement_action = false
"""

EXAMPLE_ACCOUNTS = """\
account,type,value_cad,include
Wealthsimple TFSA (EXAMPLE),TFSA,60000,yes
Wealthsimple RRSP (EXAMPLE),RRSP,90000,yes
Wealthsimple Non-registered (EXAMPLE),non-registered,40000,yes
Emergency fund (EXAMPLE),cash,20000,no
"""

EXAMPLE_FUNDS = """\
fund,value_cad,stock_weight_pct
US index ETF (EXAMPLE - look up the real weight),50000,5.0
"""

# Real NVDA daily bars from IBKR, 2026-10-22 to 2026-11-20.
EXAMPLE_PRICES = """\
date,open,high,low,close,volume
2026-10-22,217.22,218.88,211.26,212.21,71218115
2026-10-23,211.04,213.85,210.18,210.96,46141354
2026-10-26,213.06,217.75,212.61,216.00,52816857
2026-10-27,218.36,219.19,215.53,217.94,46596251
2026-10-28,219.88,219.99,214.47,215.38,53572538
2026-10-29,214.49,215.33,212.08,213.66,40502360
2026-10-30,208.89,209.06,200.91,204.64,85282321
2026-11-02,207.56,209.98,201.66,202.06,65579372
2026-11-03,207.88,209.14,205.93,206.69,50036588
2026-11-04,203.55,206.79,199.68,200.13,86483395
2026-11-05,195.99,196.23,181.46,181.60,181274270
2026-11-06,191.26,194.90,185.22,186.64,104974090
2026-11-09,172.99,179.92,170.24,178.67,281276957
2026-11-10,173.97,174.69,165.89,168.89,283458645
2026-11-11,172.77,177.54,170.77,173.73,166638456
2026-11-12,150.99,167.14,148.80,166.19,441667047
2026-11-13,169.91,170.00,158.39,162.85,249933840
2026-11-16,159.00,163.00,155.01,156.14,204591052
2026-11-17,156.92,157.46,150.33,155.46,241258442
2026-11-18,159.15,159.70,150.40,150.96,219710010
2026-11-19,152.91,158.14,145.71,145.98,203609647
2026-11-20,143.64,143.73,124.51,125.53,396935455
"""

EXAMPLES = {
    "config.toml": EXAMPLE_CONFIG,
    "accounts.csv": EXAMPLE_ACCOUNTS,
    "funds.csv": EXAMPLE_FUNDS,
    "prices.csv": EXAMPLE_PRICES,
}

# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def die(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return [
            {k.strip(): (v or "").strip() for k, v in row.items() if k}
            for row in csv.DictReader(f)
        ]


def num(row: dict, key: str, path: Path) -> float:
    try:
        return float(row[key].replace(",", "").replace("$", ""))
    except (KeyError, ValueError):
        die(f"{path.name}: bad or missing '{key}' in row {row}")


def load_inputs(folder: Path):
    cfg_path = folder / "config.toml"
    if not cfg_path.exists():
        die("config.toml not found. Run `python portfolio_risk.py init` first.")
    with cfg_path.open("rb") as f:
        cfg = tomllib.load(f)

    acc_path = folder / "accounts.csv"
    if not acc_path.exists():
        die("accounts.csv not found.")
    accounts = read_csv(acc_path)

    funds_path = folder / "funds.csv"
    funds = read_csv(funds_path) if funds_path.exists() else []

    prices_path = folder / "prices.csv"
    prices = read_csv(prices_path) if prices_path.exists() else []
    return cfg, accounts, funds, prices, (acc_path, funds_path, prices_path)


# --------------------------------------------------------------------------
# Calculations
# --------------------------------------------------------------------------


def sizing(cfg, accounts, funds, price, paths):
    acc_path, funds_path, _ = paths
    pos, lim = cfg["position"], cfg["limits"]
    fx = cfg["fx"]["usd_cad"] if pos["currency"].upper() == "USD" else 1.0

    included = [a for a in accounts if a.get("include", "yes").lower() in ("yes", "y", "true", "1")]
    base = sum(num(a, "value_cad", acc_path) for a in included)
    if base <= 0:
        die("portfolio base is zero - check accounts.csv")

    shares, cost, exit_px = pos["shares"], pos["cost_per_share"], pos["exit_price"]
    direct = shares * price * fx
    indirect = sum(
        num(f, "value_cad", funds_path) * num(f, "stock_weight_pct", funds_path) / 100
        for f in funds
    )
    exposure = direct + indirect

    planned_loss = shares * (cost - exit_px) * fx          # from cost basis
    remaining_loss = shares * max(price - exit_px, 0) * fx  # from today's price
    unrealized = shares * (price - cost) * fx

    max_loss = base * lim["risk_pct"] / 100
    cap = base * lim["concentration_pct"] / 100

    risk_per_new_share = (price - exit_px) * fx
    if risk_per_new_share > 0:
        by_risk = (max_loss - planned_loss) / risk_per_new_share
    else:
        by_risk = 0.0
    by_cap = (cap - exposure) / (price * fx)
    max_add = max(0, math.floor(min(by_risk, by_cap)))

    return {
        "fx": fx, "base": base, "included": included,
        "direct": direct, "indirect": indirect, "exposure": exposure,
        "concentration_pct": exposure / base * 100,
        "planned_loss": planned_loss, "remaining_loss": remaining_loss,
        "unrealized": unrealized,
        "risk_pct": planned_loss / base * 100,
        "max_loss": max_loss, "cap": cap,
        "by_risk": by_risk, "by_cap": by_cap, "max_add": max_add,
    }


def price_stats(prices, paths):
    """Stats from daily bars (oldest first). Returns None if no bars."""
    if not prices:
        return None
    p = paths[2]
    lows = [num(r, "low", p) for r in prices]
    vols = [num(r, "volume", p) for r in prices]
    closes = [num(r, "close", p) for r in prices]
    low_idx = min(range(len(lows)), key=lambda i: (lows[i], -i))  # latest bar on ties
    down_streak = 0
    for i in range(len(closes) - 1, 0, -1):
        if closes[i] < closes[i - 1]:
            down_streak += 1
        else:
            break
    last5 = vols[-5:]
    return {
        "bars": len(prices),
        "first_date": prices[0]["date"], "last_date": prices[-1]["date"],
        "last_close": closes[-1],
        "window_low": lows[low_idx], "low_date": prices[low_idx]["date"],
        "days_since_low": len(prices) - 1 - low_idx,
        "avg_vol_5d": sum(last5) / len(last5),
        "down_streak": down_streak,
    }


def check_rules(cfg, stats, price):
    """Return (add_checks, add_met, exit_checks, exit_triggered)."""
    add_cfg = cfg.get("add_rules", {})
    add_checks = []  # (label, met, detail)

    n = add_cfg.get("no_new_low_days", 0)
    if n:
        if stats is None:
            add_checks.append((f"No new low for {n} trading days", False, "no prices.csv"))
        elif stats["bars"] <= n:
            add_checks.append((f"No new low for {n} trading days", False,
                               f"only {stats['bars']} bars in prices.csv"))
        else:
            add_checks.append((f"No new low for {n} trading days",
                               stats["days_since_low"] >= n,
                               f"{stats['days_since_low']} days since low of "
                               f"{stats['window_low']:.2f} on {stats['low_date']}"))

    v = add_cfg.get("max_avg_volume_5d", 0)
    if v:
        if stats is None:
            add_checks.append((f"5-day avg volume below {v:,.0f}", False, "no prices.csv"))
        else:
            add_checks.append((f"5-day avg volume below {v:,.0f}",
                               stats["avg_vol_5d"] < v,
                               f"currently {stats['avg_vol_5d']:,.0f}"))

    c = add_cfg.get("min_close", 0)
    if c:
        add_checks.append((f"Last close above {c:.2f}", price > c, f"currently {price:.2f}"))

    manual = add_cfg.get("manual", {})
    require = str(add_cfg.get("manual_require", "none")).lower()
    if manual and require in ("any", "all"):
        flags = list(manual.values())
        met = any(flags) if require == "any" else all(flags)
        done = [k for k, val in manual.items() if val] or ["none yet"]
        add_checks.append((f"Fundamental events ({require} of {len(flags)})", met,
                           "true: " + ", ".join(done)))

    add_met = bool(add_checks) and all(m for _, m, _ in add_checks)

    exit_px = cfg["position"]["exit_price"]
    exit_checks = [(f"Price at or below hard exit {exit_px:.2f}", price <= exit_px,
                    f"currently {price:.2f}")]
    for k, val in cfg.get("exit_rules", {}).get("manual", {}).items():
        exit_checks.append((f"Thesis exit: {k.replace('_', ' ')}", bool(val), ""))
    exit_triggered = any(m for _, m, _ in exit_checks)
    return add_checks, add_met, exit_checks, exit_triggered


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------


def money(x: float) -> str:
    return f"-${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def report(folder: Path, price_override: float | None) -> None:
    cfg, accounts, funds, prices, paths = load_inputs(folder)
    pos, lim = cfg["position"], cfg["limits"]
    stats = price_stats(prices, paths)
    if price_override is not None:
        price, price_src = price_override, "--price"
    elif stats:
        price, price_src = stats["last_close"], f"prices.csv close {stats['last_date']}"
    else:
        price, price_src = pos["current_price"], "config.toml"

    s = sizing(cfg, accounts, funds, price, paths)
    add_checks, add_met, exit_checks, exit_triggered = check_rules(cfg, stats, price)
    t = pos["ticker"]
    line = "-" * 62

    print(f"\n{t} POSITION REPORT   (all dollar figures in CAD)")
    print(line)
    print(f"Price used            {price:.2f} {pos['currency']}  ({price_src})")
    if pos["currency"].upper() == "USD":
        print(f"USD/CAD               {s['fx']:.4f}  (from config.toml - keep it current)")

    print(f"\nPORTFOLIO BASE        {money(s['base'])}")
    for a in s["included"]:
        print(f"  {a['account'][:40]:<40} {money(num(a, 'value_cad', paths[0])):>12}")
    skipped = len(accounts) - len(s["included"])
    if skipped:
        print(f"  ({skipped} account(s) excluded)")

    print(f"\nEXPOSURE TO {t}")
    print(f"  Direct ({pos['shares']} shares)          {money(s['direct']):>12}")
    print(f"  Indirect (via funds)         {money(s['indirect']):>12}")
    print(f"  Total                        {money(s['exposure']):>12}")
    ok = s["concentration_pct"] <= lim["concentration_pct"]
    print(f"  Concentration                {s['concentration_pct']:>11.1f}%"
          f"   limit {lim['concentration_pct']:.1f}%  [{'OK' if ok else 'OVER'}]")

    print(f"\nRISK (exit at {pos['exit_price']:.2f})")
    print(f"  Unrealized gain/loss         {money(s['unrealized']):>12}")
    print(f"  Planned loss from cost       {money(s['planned_loss']):>12}")
    print(f"  Further loss from here       {money(s['remaining_loss']):>12}")
    ok = s["risk_pct"] <= lim["risk_pct"]
    print(f"  Risk as % of portfolio       {s['risk_pct']:>11.1f}%"
          f"   limit {lim['risk_pct']:.1f}%  [{'OK' if ok else 'OVER'}]")

    print(f"\nROOM TO ADD AT {price:.2f}")
    print(f"  Allowed by risk limit        {max(0, math.floor(s['by_risk'])):>8} shares")
    print(f"  Allowed by concentration     {max(0, math.floor(s['by_cap'])):>8} shares")
    print(f"  Max additional shares        {s['max_add']:>8}")
    if s["max_add"] == 0:
        print("  -> Your own limits leave no room to add at this price and exit.")

    if stats:
        print(f"\nPRICE DATA ({stats['bars']} bars, {stats['first_date']} to {stats['last_date']})")
        print(f"  Lowest low                   {stats['window_low']:.2f} on {stats['low_date']}")
        print(f"  Trading days since that low  {stats['days_since_low']}")
        print(f"  5-day average volume         {stats['avg_vol_5d']:,.0f}")
        print(f"  Consecutive down closes      {stats['down_streak']}")

    print("\nYOUR ADD CONDITIONS (all must be met)")
    for label, met, detail in add_checks:
        print(f"  [{'MET' if met else ' - '}] {label}" + (f"  ({detail})" if detail else ""))
    print(f"  => {'ALL MET' if add_met else 'NOT MET'}")

    print("\nYOUR EXIT CONDITIONS (any one triggers)")
    for label, met, detail in exit_checks:
        print(f"  [{'HIT' if met else ' - '}] {label}" + (f"  ({detail})" if detail else ""))
    print(f"  => {'EXIT RULE TRIGGERED' if exit_triggered else 'not triggered'}")

    if pos.get("account_type", "").upper() in ("TFSA", "RRSP", "FHSA"):
        print(f"\nNOTE: position is in a {pos['account_type']}. A loss there cannot be "
              "claimed for tax.")
    print(line)
    print("Checks rules you defined. Not a prediction and not investment advice.\n")


def init(folder: Path) -> None:
    for name, content in EXAMPLES.items():
        path = folder / name
        if path.exists():
            print(f"skipped {name} (already exists)")
        else:
            path.write_text(content, encoding="utf-8")
            print(f"wrote   {name}")
    print("\nEdit the files with your own numbers, then run: python portfolio_risk.py report")


def main() -> None:
    ap = argparse.ArgumentParser(description="Position sizing calculator and rule checker.")
    ap.add_argument("command", choices=["init", "report"])
    ap.add_argument("--dir", default=".", help="folder holding the input files (default: current)")
    ap.add_argument("--price", type=float, help="override the current price")
    args = ap.parse_args()
    folder = Path(args.dir)
    if not folder.is_dir():
        die(f"{folder} is not a folder")
    if args.command == "init":
        init(folder)
    else:
        report(folder, args.price)


if __name__ == "__main__":
    main()
