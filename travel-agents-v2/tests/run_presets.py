"""Run every preset on the Demo engine (free) and print one line per case. Usage: python tests/run_presets.py"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "app"))
import orchestrator  # noqa: E402
import server  # noqa: E402


def run_case(c, **extra):
    req = {"engine": "demo", "architecture": "multi", "trip": dict(c["trip"]), "budget": c["budget"],
           "preferences": dict(c["preferences"]), "faults": c.get("faults") or {}, "preset": c["id"], **extra}
    run = orchestrator.Run(req)
    orchestrator.orchestrate(run)
    return run


if __name__ == "__main__":
    for c in server.PRESETS:
        run = run_case(c)
        f = run.final or {}
        fl, ho = f.get("flight") or {}, f.get("hotel") or {}
        cv = (f.get("decision") or {}).get("combination") or {}
        fails = [l for l in run.checks if l.startswith("FAIL")]
        print(f"{c['id']:4} {f.get('status', '?'):15} {str((f.get('decision') or {}).get('label', '')):18} "
              f"flight={fl.get('airline', '-')}[{fl.get('evidence', '')}] hotel={ho.get('name', '-')} total={f.get('total_cost')} "
              f"usable={next((x.get('usable_hours') for x in f.get('combinations') or [] if x.get('viable')), None)} "
              f"rounds={f.get('rounds_used')} fails={fails[:2]}")
        if f.get("question"):
            print("      Q:", f["question"][:150])
