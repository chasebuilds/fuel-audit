"""Turn the checked rows into totals, a review queue, MPG trends, costs and the story.

The review queue groups review patterns by vehicle and ISO week and ranks the groups by how many
DIFFERENT patterns they hold, then by findings, then by potential savings. That is a count to
decide what to read first, not a score of anyone's conduct: three unrelated patterns in one
week are more worth a look than one, and each can still have an ordinary explanation.

Potential savings are dollars that would come back only if a pattern is confirmed as a loss.
A transaction with several patterns counts once in the total, at its largest estimate; the
per-pattern sums overlap and are shown apart.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from fuel_audit.checks import Review, review
from fuel_audit.loader import Dataset
from fuel_audit.model import GRADES, Finding, Txn
from fuel_audit.policy import Policy
from fuel_audit.rules import DATA_RULES, REVIEW_RULES, RULES
from fuel_audit.stats import median, rnd, slope

# Patterns with no dollar estimate: an odd hour, a far merchant or an odometer slip says
# nothing on its own about how much fuel went where.
NO_ESTIMATE = ("FA004", "FA005", "FA008")


@dataclass
class Analysis:
    dataset: Dataset
    policy: Policy
    review: Review
    totals: dict[str, Any] = field(default_factory=dict)
    queue: list[dict[str, Any]] = field(default_factory=list)
    mpg: list[dict[str, Any]] = field(default_factory=list)
    costs: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    savings: dict[str, Any] = field(default_factory=dict)
    cards: list[dict[str, Any]] = field(default_factory=list)
    story: dict[str, Any] | None = None
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def findings(self) -> list[Finding]:
        return self.review.findings


def _money(x: float) -> float:
    return rnd(x, 2)


def _grades(txns: list[Txn]) -> dict[str, float]:
    out = dict.fromkeys(GRADES, 0.0)
    for t in txns:
        out[t.grade] += t.gallons or 0.0
    return {g: rnd(v, 1) for g, v in out.items()}


def _cost_row(txns: list[Txn]) -> dict[str, Any]:
    dollars = sum(t.amount or 0.0 for t in txns)
    gal = _grades(txns)
    price = {g: rnd(sum(t.amount or 0 for t in txns if t.grade == g) / gal[g], 3)
             for g in GRADES if gal[g]}
    return {"txns": len(txns), "dollars": _money(dollars), "gallons": gal, "price": price}


def _once(findings: list[Finding]) -> dict[int, float]:
    """Largest savings estimate per transaction line."""
    out: dict[int, float] = {}
    for f in findings:
        out[f.line] = max(out.get(f.line, 0.0), f.savings)
    return out


def _mpg_rows(an: Analysis) -> list[dict[str, Any]]:
    rows = []
    for veh, ws in sorted(an.review.windows.items()):
        if not ws:
            continue
        v = an.dataset.vehicles[veh]
        third = max(1, len(ws) // 3)
        first, last = median([w.mpg for w in ws[:third]]), median([w.mpg for w in ws[-third:]])
        d0 = ws[0].day
        per_week = slope([(w.day - d0).days / 7 for w in ws], [w.mpg for w in ws])
        rows.append({
            "vehicle": veh, "type": v.type, "department": v.department,
            "mpg_min": v.mpg_min, "mpg_max": v.mpg_max, "windows": len(ws),
            "first": rnd(first), "last": rnd(last), "change_pct": rnd(100 * (last / first - 1)),
            "slope_per_week": rnd(per_week, 2),
            "below": sum(w.mpg < v.mpg_min for w in ws),
            "above": sum(w.mpg > v.mpg_max for w in ws),
            "points": [{"day": w.day.isoformat(), "mpg": rnd(w.mpg, 2), "txn": w.txn}
                       for w in ws]})
    return rows


def _story(an: Analysis) -> dict[str, Any] | None:
    pol = an.policy
    by_rule_vehicle = Counter((f.rule, f.vehicle) for f in an.findings)
    best = None
    for row in an.mpg:
        drop = -row["change_pct"]
        if (row["windows"] >= pol.story_min_windows and drop >= pol.story_min_drop_pct
                and row["slope_per_week"] < 0 and (best is None or drop > -best["change_pct"])):
            best = row
    card = None
    over: Counter[str] = Counter()
    veh_of: dict[str, set[str]] = defaultdict(set)
    txn_of = {t.line: t for t in an.dataset.txns}
    for f in an.findings:
        if f.rule == "FA001":
            c = txn_of[f.line].card
            over[c] += 1
            veh_of[c].add(f.vehicle)
    if over:
        c, n = sorted(over.items(), key=lambda x: (-x[1], x[0]))[0]
        if n >= pol.story_min_card_fills:
            vs = sorted(veh_of[c])
            card = {"card": c, "fills": n, "vehicles": vs,
                    "mpg_flags": sum(by_rule_vehicle[("FA003", v)] for v in vs),
                    "windows": sum(len(an.review.windows.get(v, [])) for v in vs)}
    if best is None and card is None:
        return None
    out: dict[str, Any] = {"vehicle": None, "card": card}
    parts = []
    if best is not None:
        veh = best["vehicle"]
        v = an.dataset.vehicles[veh]
        pts = best["points"]
        since = None
        for p in reversed(pts):
            if p["mpg"] >= v.mpg_min:
                break
            since = p["day"]
        shares = [100 * (t.gallons or 0) / v.tank for t in an.review.fills[veh]]
        over_n = by_rule_vehicle[("FA001", veh)]
        out["vehicle"] = {
            "vehicle": veh, "type": v.type, "department": v.department,
            "first": best["first"], "last": best["last"], "drop_pct": rnd(-best["change_pct"]),
            "slope_per_week": best["slope_per_week"], "windows": best["windows"],
            "below_since": since, "mpg_min": v.mpg_min, "mpg_max": v.mpg_max,
            "fill_share_pct": rnd(median(shares)), "max_share_pct": rnd(max(shares)),
            "over_capacity": over_n, "first_day": pts[0]["day"], "last_day": pts[-1]["day"]}
        s = out["vehicle"]
        below = (f" and has stayed below its expected {v.mpg_min:g} to {v.mpg_max:g} MPG since "
                 f"{since}" if since else "")
        parts.append(
            f"Vehicle {veh} ({v.type}, {v.department}): MPG fell steadily from {s['first']:g} "
            f"to {s['last']:g} ({s['drop_pct']:g}% lower, a least-squares trend of "
            f"{s['slope_per_week']:g} MPG a week over {s['windows']} fill windows from "
            f"{s['first_day']} to {s['last_day']}){below}. Its fills stayed normal size: the "
            f"median fill is {s['fill_share_pct']:g}% of the tank, the largest "
            f"{s['max_share_pct']:g}%, and {over_n or 'none'} over capacity. A steady fall with "
            "ordinary fills is a pattern to review with maintenance first (tyre pressure, a "
            "dragging brake or a fuel system leak are common causes).")
    if card is not None:
        same = best is not None and best["vehicle"] in card["vehicles"]
        vs = ", ".join(card["vehicles"])
        mpg_note = (f"{card['mpg_flags']} of that vehicle's {card['windows']} scored MPG "
                    "windows are out of range" if card["mpg_flags"] else
                    f"none of that vehicle's {card['windows']} scored MPG windows is out of "
                    "range")
        mpg_note += " (windows holding an over-capacity fill are not scored)"
        parts.append(
            f"{'Separately, card' if best is not None else 'Card'} {card['card']} shows "
            f"{card['fills']} fills over tank capacity, on vehicle {vs}, and {mpg_note}"
            + (": a different pattern on a different card and vehicle, to review on its own."
               if not same and best is not None else "."))
    out["text"] = " ".join(parts)
    return out


def analyze(ds: Dataset, policy: Policy) -> Analysis:
    rv = review(ds, policy)
    an = Analysis(ds, policy, rv)
    blocked = ds.blocked
    txns = [t for t in ds.txns if t.line not in blocked]
    found = rv.findings
    once = _once(found)
    by_line = {t.line: t for t in ds.txns}

    groups: dict[tuple[str, str], list[Finding]] = defaultdict(list)
    for f in found:
        groups[(f.vehicle, by_line[f.line].week)].append(f)
    queue = []
    for (veh, week), fs in groups.items():
        v = ds.vehicles[veh]
        lines = sorted({f.line for f in fs})
        queue.append({
            "vehicle": veh, "week": week, "type": v.type, "department": v.department,
            "cards": sorted({by_line[x].card for x in lines}),
            "patterns": len({f.rule for f in fs}), "findings": len(fs),
            "rules": sorted({f.rule for f in fs}), "txns": [by_line[x].txn for x in lines],
            "savings": _money(sum(once[x] for x in lines))})
    queue.sort(key=lambda q: (-q["patterns"], -q["findings"], -q["savings"], q["vehicle"],
                              q["week"]))
    for i, q in enumerate(queue, start=1):
        q["rank"] = i
    an.queue = queue

    by_rule = {r: {"findings": sum(f.rule == r for f in found),
                   "dollars": _money(sum(f.savings for f in found if f.rule == r))}
               for r in REVIEW_RULES}
    an.savings = {"by_rule": by_rule, "total_once": _money(sum(once.values())),
                  "per_pattern_sum": _money(sum(f.savings for f in found)),
                  "txns": len(once)}

    an.mpg = _mpg_rows(an)

    by_veh: dict[str, list[Txn]] = defaultdict(list)
    by_dept: dict[str, list[Txn]] = defaultdict(list)
    by_month: dict[str, list[Txn]] = defaultdict(list)
    for t in txns:
        by_veh[t.vehicle].append(t)
        by_dept[ds.vehicles[t.vehicle].department].append(t)
        by_month[t.month].append(t)
    tel_miles: Counter[str] = Counter()
    for t in ds.tel.values():
        tel_miles[t.vehicle] += t.miles
    an.costs = {
        "vehicle": [{"key": k, "department": ds.vehicles[k].department,
                     "type": ds.vehicles[k].type, "miles": rnd(tel_miles[k]),
                     **_cost_row(by_veh[k])} for k in sorted(by_veh)],
        "department": [{"key": k, "vehicles": len({t.vehicle for t in by_dept[k]}),
                        **_cost_row(by_dept[k])} for k in sorted(by_dept)],
        "month": [{"key": k, **_cost_row(by_month[k])} for k in sorted(by_month)]}

    per_card: dict[str, list[Txn]] = defaultdict(list)
    for t in txns:
        per_card[t.card].append(t)
    card_rules: dict[str, Counter[str]] = defaultdict(Counter)
    for f in found:
        card_rules[by_line[f.line].card][f.rule] += 1
    an.cards = [{"card": c, "vehicles": sorted({t.vehicle for t in ts}), "txns": len(ts),
                 "findings": sum(card_rules[c].values()),
                 "rules": {r: card_rules[c][r] for r in REVIEW_RULES if card_rules[c][r]}}
                for c, ts in sorted(per_card.items())
                if card_rules[c] or len({t.vehicle for t in ts}) > 1]

    an.story = _story(an)

    days = sorted({t.day for t in ds.tel.values()})
    missing = 0
    if days:
        d, end = days[0], days[-1]
        while d <= end:
            if d.weekday() not in policy.weekend_days:
                missing += sum(1 for v in ds.vehicles.values()
                               if v.in_service_on(d) and (v.vehicle, d) not in ds.tel)
            d += timedelta(days=1)
    an.counts = {**rv.counts, "weekdays_without_telematics": missing,
                 "routes_without_box": sum(1 for t in ds.tel.values() if t.box is None)}

    stamps = [t.day for t in txns]
    an.totals = {
        "rows": len(ds.txns), "analyzed": len(txns), "error_rows": len(blocked),
        "data_findings": len(ds.issues), "review_findings": len(found),
        "review_txns": len(once), "vehicle_weeks": len(queue),
        "vehicles_in_queue": len({q["vehicle"] for q in queue}),
        "multi_pattern_weeks": sum(q["patterns"] > 1 for q in queue),
        "vehicles": len(ds.vehicles), "cards": len({t.card for t in txns}),
        "dollars": _money(sum(t.amount or 0.0 for t in txns)), "gallons": _grades(txns),
        "telematics_miles": rnd(sum(tel_miles.values())), "telematics_days": len(ds.tel),
        "first_day": min(stamps).isoformat() if stamps else None,
        "last_day": max(stamps).isoformat() if stamps else None,
        "savings_once": an.savings["total_once"]}
    return an


def rule_counts(an: Analysis) -> dict[str, int]:
    c = Counter(i.rule for i in an.dataset.issues) + Counter(f.rule for f in an.findings)
    return {r: c.get(r, 0) for r in RULES}


__all__ = ["DATA_RULES", "NO_ESTIMATE", "REVIEW_RULES", "Analysis", "analyze", "rule_counts"]
