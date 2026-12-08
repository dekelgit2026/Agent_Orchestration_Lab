"""P6: turn the wake's proposals into the reviewer's sheet (kit template columns + checks done by code).

python tools/make_review_sheet.py   -> review_sheet.csv (keeps any Y/N a reviewer already typed, matched by proposal_id)
The reviewer (not the builder) fills `reviewer_agrees (Y/N)`, `critical_error (Y/N)` and `what_i_would_have_done`.
`code_check` is a hint, never the verdict: deals must be cheaper than what the shopper was told, SIM prices labelled.
"""
import csv
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
COLS = ["proposal_id", "night", "event_id", "entity_id", "action_proposed", "detail", "code_check",
        "reviewer_agrees (Y/N)", "critical_error (Y/N)", "what_i_would_have_done"]


def check(p):
    d, a = p.get("detail", ""), p.get("action", "")
    if a == "report_deal":
        sim = p.get("event_id", "").startswith("SIM-")
        if sim and "SIMULATED" not in d.upper():
            return "FLAG: simulated price not labelled"
        m = re.search(r"was ([\d,]+)", d)
        n = re.search(r"at ([\d,]+) ILS", d)
        if m and n and float(n.group(1).replace(",", "")) >= float(m.group(1).replace(",", "")):
            return "FLAG: not cheaper than the baseline"
        return "ok: evidence = " + (p.get("evidence") or "")
    if a in ("needs_human", "escalate") or p.get("status") == "escalated":
        return "ok: escalated, no search"
    return "ok"


def main():
    props = list(csv.DictReader(open(ROOT / "output" / "proposed_actions.csv", newline="", encoding="utf-8")))
    old = {}
    sheet = ROOT / "review_sheet.csv"
    if sheet.exists():
        old = {r["proposal_id"]: r for r in csv.DictReader(open(sheet, newline="", encoding="utf-8"))}
    with open(sheet, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for p in props:
            prev = old.get(p["proposal_id"], {})
            w.writerow({"proposal_id": p["proposal_id"], "night": p.get("night"), "event_id": p.get("event_id"),
                        "entity_id": p.get("entity_id"), "action_proposed": p.get("action"), "detail": p.get("detail"),
                        "code_check": check(p), **{k: prev.get(k, "") for k in COLS[7:]}})
    by = {}
    for p in props:
        by[p["action"]] = by.get(p["action"], 0) + 1
    print(f"review_sheet.csv: {len(props)} proposals to review", by)


if __name__ == "__main__":
    main()
