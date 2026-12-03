"""Run every preset on the Demo engine (free) and print one line per case. Usage: python tests/run_presets.py [--proceed]"""
import pathlib
import sys

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))
import db  # noqa: E402
import orchestrator  # noqa: E402
import server  # noqa: E402


def run_case(c, **extra):
    req = {"engine": "demo", "architecture": "multi", "need": c["need"], "budget": c["budget"], "faults": c.get("faults") or {},
           "catalog": c.get("catalog") or "sample", "preset": c["id"], **extra}
    run = orchestrator.Run(req)
    orchestrator.orchestrate(run)
    return run


if __name__ == "__main__":
    db.init()
    proceed = "--proceed" in sys.argv
    for c in server.PRESETS:
        run = run_case(c, **({"proceed": True} if proceed else {}))
        f = run.final or {}
        top = (f.get("picks") or [{}])[0]
        fails = [l for l in run.checks if l.startswith("FAIL")]
        print(f"{c['id']:4} {f.get('status', '?'):18} {str((f.get('decision') or {}).get('label', '')):32} "
              f"#1={top.get('brand', '-')} {top.get('model', '')} [{(top.get('offer') or {}).get('evidence', '')}] "
              f"picks={len(f.get('picks') or [])} research={f.get('research_rounds')} fails={fails[:2]}")
