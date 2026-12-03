"""Build review-pack/ : agent definitions, setup and live-run results of both orchestrations, for an external critique.

python make_review_pack.py            -> review-pack/ (folder) + dist/review-pack.zip + review-pack/REVIEW_PACK.md (one file to paste)
Never includes .env, keys, or the SQLite DB. Refuses to finish if a key pattern is found.
"""
import json, pathlib, re, shutil, subprocess, sys, zipfile

LAB = pathlib.Path(__file__).resolve().parent
OUT = LAB / "review-pack"
KEY = re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}")

SYSTEMS = {
    "shopiq": {"dir": "shopiq-agents", "check": "tools/check_shop.py",
               "agents": ["product-scout", "deal-hunter", "review-analyst", "recommender"],
               "result_files": ["request.json", "need.json", "scout.json", "deals.json", "reviews.json", "recommendation.json", "final.json"],
               "runs": [("20261202-165351-6f63", "S3 tight budget 1,800 - SAMPLE catalog (re-run today)"),
                        ("20261202-165353-2aa7", "same 1,800 query - REAL catalog (re-run today)"),
                        ("20261202-164718-9332", "S3 tight budget - the user's own run"),
                        ("20261202-125826-35a0", "R1 real gaming laptop 6,500"),
                        ("20261202-114029-c868", "S10 work laptop 4,500 (sample)"),
                        ("20261202-122420-f69b", "S6 - recommender returned no picks (partial / FAIL)")]},
    "travel": {"dir": "travel-agents-v2", "check": "tools/check_trip.py",
               "agents": ["flight-searcher", "hotel-searcher", "activity-planner", "area-guide"],
               "result_files": ["request.json", "trip.json", "flight.json", "hotel.json", "activities.json", "area.json", "final.json"],
               "runs": [("20261202-010108-b532", "T8 business trip flight + 2 nights (current code)"),
                        ("20261202-010553-bbe2", "custom request by the user - partial / FAIL (current code)"),
                        ("20261202-010512-b242", "custom request by the user - partial / FAIL (current code)"),
                        ("20261202-004624-0cac", "T7 connectors down -> web fallback (code ~15 min older)"),
                        ("20261202-001029-84bc", "T1 normal Athens 5,000 (older code: before top-3 / area-guide)")]},
}

# rendered at runtime by the system's own code, so the reviewer sees exactly what the model receives
DUMP = r'''
import json, sys
sys.path.insert(0, "app")
import agents, tools
names = json.loads(sys.argv[1])
out = {"system_prompts": {a: agents.system_prompt(a) for a in names},
       "agent_tools": {a: getattr(tools, "AGENT_TOOLS", {}).get(a) for a in names},
       "tool_schemas": getattr(tools, "TOOLS", {}),
       "web_sources_tier2": getattr(tools, "WEB_SOURCES", {}), "blocked_sources": getattr(tools, "BLOCKED_SOURCES", [])}
for k in ("SKILL_OF", "CONTRACT", "WEIGHTS", "TIER_SCORE", "REL_ADJ"):
    if hasattr(agents, k): out[k] = getattr(agents, k)
print(json.dumps(out, ensure_ascii=False, default=str))
'''


def runtime_setup(sysdir, names):
    r = subprocess.run([sys.executable, "-c", DUMP, json.dumps(names)], cwd=sysdir, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise SystemExit(f"could not render prompts in {sysdir}:\n{r.stderr}")
    return json.loads(r.stdout)


def fence(text, lang=""):
    return f"\n```{lang}\n{text.rstrip()}\n```\n"


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    md = [(LAB / "REVIEW_BRIEF.md").read_text(encoding="utf-8")]
    for key, cfg in SYSTEMS.items():
        src, dst = LAB / cfg["dir"], OUT / key
        (dst / "definitions").mkdir(parents=True)
        (dst / "code").mkdir()
        # 1. written definitions
        shutil.copy(src / "CLAUDE.md", dst / "definitions" / "CLAUDE.md (orchestrator contract).md")
        for f in sorted((src / ".claude" / "agents").glob("*.md")):
            shutil.copy(f, dst / "definitions" / f"agent - {f.name}")
        for f in sorted((src / ".claude" / "skills").glob("*/SKILL.md")):
            shutil.copy(f, dst / "definitions" / f"skill - {f.parent.name}.md")
        # 2. what the model actually receives
        setup = runtime_setup(src, cfg["agents"])
        (dst / "runtime_setup.json").write_text(json.dumps(setup, indent=2, ensure_ascii=False), encoding="utf-8")
        # 3. code + validator
        for rel in ("app/orchestrator.py", "app/agents.py", "app/tools.py", "app/engines.py", cfg["check"]):
            shutil.copy(src / rel, dst / "code" / pathlib.Path(rel).name)
        # 4. runs
        md.append(f"\n\n---\n\n# SYSTEM: {key.upper()} ({cfg['dir']})\n")
        md.append("\n## Orchestrator contract (CLAUDE.md)\n" + fence((src / "CLAUDE.md").read_text(encoding="utf-8"), "markdown"))
        md.append("\n## Agents as the model receives them (system prompt = agent definition + skill + output contract + source rules)\n")
        for a in cfg["agents"]:
            md.append(f"\n### {a}\nTools: {', '.join(setup['agent_tools'].get(a) or []) or 'none'}\n" + fence(setup["system_prompts"][a]))
        md.append("\n## Source policy\n" + fence(json.dumps({"tier2_web_allowlist": setup["web_sources_tier2"], "never_searched": setup["blocked_sources"]}, indent=1), "json"))
        md.append("\n## Runs (live model: Claude API, claude-sonnet-5-5)\n")
        for rid, label in cfg["runs"]:
            rd = src / "runs" / rid
            if not (rd / "final.json").exists():
                continue
            out = dst / "runs" / f"{rid} - {re.sub(r'[^A-Za-z0-9 ,.+-]', '', label)[:60]}"
            out.mkdir(parents=True)
            for fn in cfg["result_files"] + ["agent_runs.json"]:
                if (rd / fn).exists():
                    shutil.copy(rd / fn, out / fn)
            chk = subprocess.run([sys.executable, str(src / cfg["check"]), str(rd)], capture_output=True, text=True, encoding="utf-8").stdout
            (out / "validator_output.txt").write_text(chk, encoding="utf-8")
            md.append(f"\n### Run {rid} - {label}\n")
            for fn in cfg["result_files"]:
                if (rd / fn).exists() and fn != "need.json":
                    data = json.loads((rd / fn).read_text(encoding="utf-8") or "null")
                    if fn == "final.json" and isinstance(data, dict):   # drop bulky duplicates for the paste version
                        for k in ("manual_links", "agent_outcomes", "candidates"):
                            data.pop(k, None)
                        for p in data.get("picks") or []:
                            p.pop("all_offers", None)
                    md.append(f"\n**{fn}**\n" + fence(json.dumps(data, indent=1, ensure_ascii=False), "json"))
            md.append("\n**validator output**\n" + fence(chk))
    text = "".join(md)
    (OUT / "REVIEW_PACK.md").write_text(text, encoding="utf-8")
    shutil.copy(LAB / "REVIEW_BRIEF.md", OUT / "REVIEW_BRIEF.md")
    # safety: no keys anywhere
    for f in OUT.rglob("*"):
        if f.is_file() and KEY.search(f.read_text(encoding="utf-8", errors="ignore")):
            shutil.rmtree(OUT)
            raise SystemExit(f"KEY PATTERN FOUND in {f.name} - pack deleted, nothing written")
    (LAB / "dist").mkdir(exist_ok=True)
    zp = LAB / "dist" / "review-pack.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in OUT.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(LAB))
    n = sum(1 for f in OUT.rglob("*") if f.is_file())
    print(f"review-pack/: {n} files; REVIEW_PACK.md {len(text) // 1000} KB (~{len(text) // 4000}k tokens); {zp.name} {zp.stat().st_size // 1000} KB; no keys found")


if __name__ == "__main__":
    main()
