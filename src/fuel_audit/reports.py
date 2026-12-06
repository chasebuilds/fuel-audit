"""Text, JSON and CSV outputs."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from fuel_audit import __version__
from fuel_audit.analysis import NO_ESTIMATE, Analysis, rule_counts
from fuel_audit.model import GRADES, Finding
from fuel_audit.rules import RULES

NOTE = ("All data is synthetic: Synthetic Fleet Co. (fictional). Every finding is a pattern to "
        "review, not a conclusion about what happened or who did it; savings are potential, "
        "only if a pattern is confirmed. Thresholds are local policy examples.")


def _rows(an: Analysis) -> list[Finding]:
    return sorted(an.dataset.issues + an.findings, key=lambda f: (f.line, f.rule))


def findings_csv(an: Analysis) -> str:
    by_line = {t.line: t for t in an.dataset.txns}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["line", "txn", "vehicle", "card", "driver", "rule", "severity", "field",
                "savings_if_confirmed", "text"])
    for f in _rows(an):
        t = by_line[f.line]
        w.writerow([f.line, f.txn, f.vehicle, t.card, t.driver, f.rule, f.severity, f.field,
                    f"{f.savings:.2f}", f.text])
    return buf.getvalue()


def num(v: float | None, places: int = 1) -> str:
    """A rounded number for display: a dash when missing, never a negative zero."""
    if v is None:
        return "-"
    r = round(v, places)
    return f"{0.0 if r == 0 else r:g}"


def money(v: float) -> str:
    r = round(v, 2)
    return f"${0.0 if r == 0 else r:,.2f}"


def gallons_text(g: dict[str, float]) -> str:
    return ", ".join(f"{g[k]:,.1f} {k}" for k in GRADES if g.get(k)) or "0"


def to_json(an: Analysis) -> str:
    counts = rule_counts(an)
    p = an.policy
    data: dict[str, Any] = {
        "tool": "fuel-audit", "version": __version__, "note": NOTE, "policy": p.name,
        "totals": an.totals, "counts": an.counts,
        "rules": {r: {"severity": RULES[r].severity, "title": RULES[r].title,
                      "count": counts[r]} for r in RULES},
        "story": an.story, "queue": an.queue, "savings": an.savings, "mpg": an.mpg,
        "costs": an.costs, "cards": an.cards,
        "findings": [{"line": f.line, "txn": f.txn, "vehicle": f.vehicle, "rule": f.rule,
                      "severity": f.severity, "field": f.field, "text": f.text,
                      "savings_if_confirmed": f.savings} for f in _rows(an)],
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _table(headers: list[str], rows: list[list[object]]) -> list[str]:
    cells = [[str(c) for c in r] for r in rows]
    widths = [max(len(h), *(len(r[i]) for r in cells)) if cells else len(h)
              for i, h in enumerate(headers)]
    out = ["  ".join(h.ljust(w) for h, w in zip(headers, widths, strict=True)).rstrip()]
    for r in cells:
        out.append("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())
    return out


def to_text(an: Analysis) -> str:
    t, c = an.totals, an.counts
    out = [f"fuel-audit {__version__}", NOTE, "", f"Policy: {an.policy.name}",
           f"Rows {t['rows']}, analyzed {t['analyzed']}, left out for a data error "
           f"{t['error_rows']} ({t['data_findings']} data findings)",
           f"Review findings {t['review_findings']} on {t['review_txns']} transactions in "
           f"{t['vehicle_weeks']} vehicle-weeks ({t['multi_pattern_weeks']} with more than one "
           "pattern)",
           f"Spend {money(t['dollars'])}; gallons {gallons_text(t['gallons'])}; telematics "
           f"miles {t['telematics_miles']:,.1f}",
           f"Potential savings if confirmed {money(t['savings_once'])} (each transaction "
           "counted once)",
           f"Not checked: odometer not entered {c['odometer_missing']}, no telematics that day "
           f"{c['odometer_no_telematics']}, price without enough nearby fills "
           f"{c['price_not_compared']}, far merchant without a route box "
           f"{c['location_not_checkable']}; MPG windows scored {c['windows_scored']}, skipped "
           f"{c['windows_skipped']}", ""]
    if an.story:
        out += ["Story: " + an.story["text"], ""]
    out.append("Review queue (top 15): distinct patterns per vehicle-week")
    out += _table(["rank", "vehicle", "week", "patterns", "findings", "rules", "savings"],
                  [[q["rank"], q["vehicle"], q["week"], q["patterns"], q["findings"],
                    " ".join(q["rules"]), money(q["savings"])] for q in an.queue[:15]]) + [""]
    out.append("MPG by vehicle (fill windows; first and last third medians)")
    out += _table(["vehicle", "type", "range", "windows", "first", "last", "change %",
                   "per week", "below", "above"],
                  [[m["vehicle"], m["type"], f"{m['mpg_min']:g}-{m['mpg_max']:g}",
                    m["windows"], num(m["first"]), num(m["last"]), num(m["change_pct"]),
                    num(m["slope_per_week"], 2), m["below"], m["above"]] for m in an.mpg])
    out.append("")
    for dim in ("department", "month"):
        out.append(f"Cost by {dim}")
        out += _table([dim, "txns", "dollars", "gallons"],
                      [[r["key"], r["txns"], money(r["dollars"]), gallons_text(r["gallons"])]
                       for r in an.costs[dim]]) + [""]
    out.append("Findings by rule (potential savings if confirmed; a transaction can carry more "
               "than one)")
    counts = rule_counts(an)
    out += _table(["rule", "severity", "count", "savings", "title"],
                  [[r, RULES[r].severity, counts[r],
                    "not estimated" if r in NO_ESTIMATE else
                    money(an.savings["by_rule"][r]["dollars"]) if r in an.savings["by_rule"]
                    else "-", RULES[r].title] for r in RULES])
    return "\n".join(out) + "\n"
