#!/usr/bin/env python3
"""Estimate what each paid code path costs per day: on a normal day and in the worst case.

Every number comes from an assumptions file you can read and argue with.
A value of null means "nothing in the code limits this", and any path with a
null in its worst case has no ceiling, until a budget group caps it.

Usage:
  python estimate.py assumptions.json [--json out.json]

assumptions.json:
{
  "prices_usd_per_mtok": {"claude-sonnet-5-5": {"input": 2, "cache_write": 2.5, "cache_read": 0.1, "output": 10}},
  "unit_prices_usd": {"sms": 0.08},
  "budgets_usd_per_day": {"llm": 100},            # optional hard caps enforced in code
  "paths": [
    {"name": "POST /chat", "model": "claude-sonnet-5-5", "budget": "llm",
     "triggers_per_day":   {"expected": 4000, "worst": null, "why": "no rate limit"},
     "calls_per_trigger":  1,
     "input_tokens":       {"expected": 2500, "worst": null, "why": "client sends full history"},
     "cached_input_tokens": 8000,
     "cache_write_tokens": 0,
     "output_tokens":      {"expected": 400, "worst": 1024}},
    {"name": "POST /login/otp", "unit": "sms",
     "triggers_per_day": {"expected": 1000, "worst": 3000}, "units_per_trigger": 1}
  ]
}
A plain number means expected == worst. Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

INF = math.inf
TOKEN_FIELDS = [("input_tokens", "input"), ("cached_input_tokens", "cache_read"),
                ("cache_write_tokens", "cache_write"), ("output_tokens", "output")]


def value(spec, scenario):
    """Return (number or INF, reason) for one factor in one scenario."""
    if spec is None:
        return INF, None
    if isinstance(spec, (int, float)):
        return float(spec), None
    v = spec.get(scenario, spec.get("expected"))
    return (INF if v is None else float(v)), spec.get("why")


def path_cost(path, prices, units, scenario):
    """Daily cost of one path, plus the reasons for any unbounded factor."""
    unbounded = []

    def get(field, default=None):
        spec = path.get(field, default)
        v, why = value(spec, scenario)
        if v == INF:
            unbounded.append(f"{field}" + (f" ({why})" if why else ""))
        return v

    triggers = get("triggers_per_day")
    if "unit" in path:
        per_trigger = get("units_per_trigger", 1) * units[path["unit"]]
    else:
        p = prices[path["model"]]
        calls = get("calls_per_trigger", 1)
        per_call = 0.0
        for field, price_key in TOKEN_FIELDS:
            if field in path:
                tokens = get(field)
                per_call = INF if tokens == INF else per_call + tokens * p[price_key] / 1e6
        per_trigger = calls * per_call
    cost = INF if INF in (triggers, per_trigger) else triggers * per_trigger
    return cost, unbounded


def money(x):
    if x == INF:
        return "no limit"
    return f"${x:,.0f}" if x >= 100 else f"${x:,.2f}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("assumptions")
    ap.add_argument("--json", dest="json_out")
    args = ap.parse_args()

    data = json.loads(Path(args.assumptions).read_text(encoding="utf-8"))
    prices = data.get("prices_usd_per_mtok", {})
    units = data.get("unit_prices_usd", {})
    budgets = data.get("budgets_usd_per_day", {})

    rows, groups = [], {}
    for path in data["paths"]:
        exp, _ = path_cost(path, prices, units, "expected")
        worst, why = path_cost(path, prices, units, "worst")
        rows.append({"name": path["name"], "expected": exp, "worst": worst, "unbounded": why,
                     "budget": path.get("budget")})
        g = groups.setdefault(path.get("budget"), {"expected": 0.0, "worst": 0.0})
        g["expected"] += exp
        g["worst"] += worst

    total = {"expected": 0.0, "worst": 0.0}
    for name, g in groups.items():
        cap = budgets.get(name) if name else None
        for k in total:
            total[k] += min(g[k], cap) if cap is not None else g[k]

    w = max(len(r["name"]) for r in rows) + 2
    print(f"{'Path':<{w}}{'Normal day':>14}{'Worst day':>14}")
    for r in rows:
        worst = money(r["worst"])
        if r["worst"] == INF and r["budget"] in budgets:
            worst = "budget cap"
        print(f"{r['name']:<{w}}{money(r['expected']):>14}{worst:>14}")
    for name, cap in budgets.items():
        if name in groups:
            print(f"{'  daily budget cap: ' + name:<{w}}{'':>14}{'max ' + money(cap):>14}")
    print("-" * (w + 28))
    print(f"{'Total per day':<{w}}{money(total['expected']):>14}{money(total['worst']):>14}")
    print(f"{'Total per 30 days':<{w}}{money(total['expected'] * 30):>14}{money(total['worst'] * 30):>14}")

    open_paths = [r for r in rows if r["unbounded"] and not (r["budget"] and r["budget"] in budgets)]
    if open_paths:
        print("\nNo ceiling on:")
        for r in open_paths:
            print(f"  {r['name']}: {', '.join(r['unbounded'])}")

    if args.json_out:
        def clean(x):
            return None if x == INF else round(x, 4)
        Path(args.json_out).write_text(json.dumps({
            "paths": [{**r, "expected": clean(r["expected"]), "worst": clean(r["worst"])} for r in rows],
            "total_per_day": {k: clean(v) for k, v in total.items()},
        }, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
