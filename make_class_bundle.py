"""Build dist/agent-orchestration-lab.zip for the class laptop.
Includes code, agent definitions, fixtures and the kit's sample runs (history lives in the git repo).
Excludes API keys (.env), run folders, the SQLite file (rebuilt from fixtures on first start) and caches.
Refuses to build if anything that looks like an API key would be included."""
import pathlib
import re
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent
OUT = ROOT / "dist" / "agent-orchestration-lab.zip"
INCLUDE = ["travel-agents-v2", "shopiq-agents", "lab-hub", "start_lab.ps1", "README.md", "ARCHITECTURE.md", "README_CLASS.md", "V2_PLAN.md", "requirements.txt",
           "make_class_bundle.py", ".claude/launch.json"]
KEEP_RUNS = {"sample-pass", "sample-fail"}          # the kit's validator samples
KEY = re.compile(rb"sk-ant-[A-Za-z0-9_\-]{20,}")


def skip(rel):
    parts = rel.parts
    name = rel.name
    if name == ".env" or name.endswith((".db", ".db-journal", ".pyc")) or "__pycache__" in parts:
        return True
    if "runs" in parts:
        i = parts.index("runs")
        return len(parts) > i + 1 and parts[i + 1] not in KEEP_RUNS
    return False


def main():
    files = []
    for item in INCLUDE:
        p = ROOT / item
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            files += [f for f in p.rglob("*") if f.is_file()]
    files = [f for f in files if not skip(f.relative_to(ROOT))]
    leaks = [f for f in files if f.stat().st_size < 5_000_000 and KEY.search(f.read_bytes())]
    if leaks:
        print("REFUSING: possible API key in:", *[str(f.relative_to(ROOT)) for f in leaks], sep="\n  ")
        return 1
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, pathlib.Path("agent-orchestration-lab") / f.relative_to(ROOT))
    print(f"wrote {OUT.relative_to(ROOT)}: {len(files)} files, {OUT.stat().st_size / 1e6:.1f} MB, no keys found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
