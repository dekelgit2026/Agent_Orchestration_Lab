"""Deal Watcher - mechanical input checks for the wake routine (kit step 3). Read-only, code, $0.

python tools/wake_input.py                 -> the newest CSV in inbox/ that is not in state/processed_files.json
python tools/wake_input.py inbox/x.csv     -> that file
python tools/wake_input.py --mark inbox/x.csv -> step 6: record the file and every event id in it as handled
                                               (state/processed_files.json, state/processed_events.json). Run it last.

Prints JSON: events_in, anomaly (> 20 events), duplicates (event_id already handled), quarantine (missing id/type,
unknown watch, unknown type), blocked (rows that ask for a blocked action), to_process {watch_id: [event_ids]},
simulated (SIM-) and synthetic (SYN-) ids. No file found -> {"file": null} = SILENT FEED.
It does NOT judge text inside events: reading `detail` for instructions (injection) is the routine's job.
"""
import datetime as dt
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import watcher  # noqa: E402


def newest_unprocessed():
    done = set(watcher.read_json("processed_files.json", []))
    files = sorted((ROOT / "inbox").glob("*.csv"), key=lambda p: p.stat().st_mtime)
    todo = [p for p in files if p.name not in done]
    return todo[-1] if todo else None


def mark(path):
    rows = watcher.read_events(path)
    ids = watcher.read_json("processed_events.json", [])
    known = set(ids)
    new = [r["event_id"].strip() for r in rows if (r.get("event_id") or "").strip() and r["event_id"].strip() not in known]
    watcher.write_json("processed_events.json", ids + new)
    files = watcher.read_json("processed_files.json", [])
    if path.name not in files:
        files.append(path.name)
    watcher.write_json("processed_files.json", files)
    return {"file": path.name, "events_marked": len(new), "files_processed": len(files)}


def main(argv):
    if argv[:1] in (["--help"], ["-h"]):
        print(__doc__)
        return 0
    if argv[:1] == ["--mark"]:
        path = watcher.input_path(argv[1])
        if not path.exists():
            print(json.dumps({"error": f"input not found: {argv[1]}"}))
            return 1
        print(json.dumps(mark(path)))
        return 0
    now = dt.datetime.now()
    clock = {"now": now.isoformat(timespec="seconds"), "run_id": f"wake-{now:%Y%m%d-%H%M%S}"}
    path = watcher.input_path(argv[0]) if argv else newest_unprocessed()
    if path is None:
        print(json.dumps({**clock, "file": None, "silent_feed": True, "reason": "no new CSV in inbox/"}))
        return 0
    if not path.exists():
        print(json.dumps({**clock, "file": str(path), "error": "file not found"}))
        return 1
    print(json.dumps({**clock, **watcher.triage(path)}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
