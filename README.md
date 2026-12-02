# ShopIQ - shopping agent orchestration (V2)

Find the best laptop / dishwasher (or other IT & household goods) for a need and a budget, from Israeli shops,
with evidence. Search only: nothing is bought.

```
cd shopiq-agents
python app/server.py          # http://localhost:8766  (travel console stays on 8765)
python -m unittest discover -s tests     # 22 regression tests, Demo engine, free
```
Python 3.10+, stdlib only; `pip install anthropic` for the Claude API engine. Put `ANTHROPIC_API_KEY=...` in `.env` (git-ignored).

## What V2 changed (V1 = git tag `v1-baseline`)
**Code fetches and computes; the model judges.** The contract is in [CLAUDE.md](CLAUDE.md).
- **Free feasibility gate:** fewer than 2 models fit the budget -> the user is asked before anything is spent.
- **Evidence classes:** every price is `synthetic`, `snapshot`, `cache`, `live` or `estimate`. Unknown shipping stays
  unknown. Code computes the totals, and an unsourced price is never used.
- **Research on evidence, not only on errors:** one shared step with 3 web searches per run, for the finalists.
- **Judgement:** code scores and fit-to-use checks; the recommender gives verdicts (recommended / acceptable /
  not recommended) and may say "don't buy this - X for +N ILS is better".
- **Routing:** accept / revise / research_required / abstain. Code gates only downgrade.
- **Run budget:** 8 agent calls, 40 tool calls, 180 s, $0.20 cap. Typical live run $0.03-0.07: Haiku for the
  data agents, Sonnet for the recommender.

## Architecture: a pipeline with dependencies
```
need -> feasibility gate (code, $0) -> orchestrator
          --1--> product-scout (catalog + code coverage hint; web specs if new category)
          --2--> deal-hunter  || review-analyst      (parallel: both need only the candidate list)
          ----> evidence rules (code) -> research step? (insufficient / stale / unrated: one shared web step)
          --3--> recommender (no tools; judges code scores + fit-to-use -> verdicts, decision, alternatives)
          ----> code gates + tools/check_shop.py -> route: accept | revise | research_required | abstain
          ----> learn first-hand offers into SQLite (6h TTL) -> assemble decision, picks, red flags, manual links
```
Compare with the trip planner (flat parallel fan-out): here later stages depend on earlier ones, and a failure
re-runs only the cheap last stage - scouting, prices and reviews are reused, not re-bought.

## Why a database here
Products are stable (brand, model, specs, aliases); prices are volatile. `data/shopiq.db` (SQLite, rebuilt from
`fixtures/` if missing) holds the catalog, offers with an expiry (6h), review summaries and a tool cache.
The deal hunter checks `price_cache` first: measured live, a repeat search used 4 tool calls instead of 13
(about 37% cheaper and 40% faster for that agent). Demo-learned (simulated) rows are kept apart from live ones.
Prompt caching is on for every Claude API call; each run shows cost with and without the cache.

## Two catalogs (switch in Mission Control)
- **Sample (synthetic):** fictional models (-F#) for free, repeatable tests (cases 1-10). Photos are labelled illustrations.
- **Real snapshot:** `fixtures/catalog_real.json` - 22 real models (laptops incl. gaming, dishwashers, refrigerators) seen on
  public Zap model pages on the build date, each with a verified real photo (the page's own share image, hotlinked, not stored),
  lowest Zap price, store count and Zap rating where shown. Prices are a **dated snapshot**, flagged as such in every result.
  Specs are partial: unseen specs are omitted, never guessed (and an unknown spec fails a must-have). Cases R1-R3.
- Rebuild/extend: `python tools/build_catalog.py laptop dishwasher refrigerator` (robots.txt respected; Zap search page never
  used; ~$0.25-1.30 per category; merges, never wipes). The DB reloads the snapshot on the next server start.

## Sources
- Tier 1 (lab): local catalog/offers/reviews (SYNTHETIC fixtures with real Israeli shop names).
- Tier 2 (only after Tier 1 fails, enforced in code): web search on zap.co.il, wallashops.co.il, ksp.co.il,
  ivory.co.il, bug.co.il, payngo.co.il, lastprice.co.il, shekem-electric.co.il (+ manufacturer/review sites).
  **The automated-access terms of these sites were NOT verified - check before use.**
- Never searched (terms prohibit robots/data extraction): Amazon, AliExpress, eBay (and Booking.com/Airbnb).
  The result offers them as manual links for the shopper to open.

## Console
Mission Control (10 test cases, fault switches, engine Demo / Claude Code / Claude API), Architecture
(Local diagram with replay, Operational gap analysis), Run Inspector (every stage, each agent's mission, tool
calls, model turns, cache hits, results, health), Runs & Scorecard (incl. DB stats and cost with/without cache).

## Files
`app/orchestrator.py` pipeline · `app/agents.py` prompts + Demo policies · `app/tools.py` tools + source policy ·
`app/db.py` SQLite · `app/engines.py` Demo / Claude Code / Claude API (prompt caching) · `tools/check_shop.py` validator ·
`.claude/agents/*.md`, `.claude/skills/*` agent definitions · `fixtures/` synthetic data · `runs/<id>/` evidence per run.
