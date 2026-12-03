# ShopIQ & TravelIQ: V2 plan

> **Status (2 Dec 2026): approved. ShopIQ V2 is implemented** on branch `shopiq/v2` (V1 = tag `v1-baseline`).
> **Travel V2 is implemented** on branch `travel/v2` (git was set up; V1 = tag `v1-baseline`). The evaluation (§5) is
> not started.
>
> **Travel: measured**
> - **Tests:** 16 regression tests pass, and all 11 Demo presets give their documented outcome. Two presets are new:
>   T10 (Tel Aviv → Rome, typed as city names) and T11 (a misspelled place).
> - **Live:** Athens (covered) $0.0099, with 5 Haiku calls and a success. Rome (not covered) about $0.05, with
>   4 web searches. Your dates had no prices, so the result shows nearby-date reference prices converted by code
>   (e.g. a nonstop 7–13 Jan at 397 ILS per person).
>
> **Bug fix: places.** V1 understood only 3-letter codes, and "Rome" left the agents asking for an airport.
> `app/places.py` now resolves city / airport / metro names in code: a built-in table, then one small Haiku call on
> live engines, then a question with suggestions. It is called at intake, before any agent runs.
>
> **Changes against the plan**
> - Activities are trimmed to the usable time by code instead of re-delegating the activity-planner. It's cheaper and
>   deterministic.
> - Coverage is checked in code at intake. An uncovered route gets web-only research from the first call, with no
>   wasted connector calls.
> - Agents report prices seen for other dates as `reference_prices`. Dates stay a hard constraint.
> - The combination step picks only pairs that respect max stops and each agent's budget share, and keeps the
>   specialists' quality ranking. In T5, it therefore picks a compliant flight from the same results instead of
>   re-delegating. That's cheaper than V1, so the T5 preset no longer shows a re-delegation.
>
> **ShopIQ: measured, not estimated**
> - **Tests:** 22 regression tests pass (`python -m unittest discover -s tests`), and all 13 Demo presets give their
>   documented V2 outcome with no validator FAIL.
> - **Live smoke runs:** 10 runs, about $0.75 in total. The last version costs **$0.03-0.07 per run**: Haiku for
>   scout / deal-hunter / review-analyst about $0.002-0.004 each, the Sonnet recommender about $0.02-0.03, web
>   searches $0.01 each. A run stopped by the feasibility gate costs $0. No run reached the $0.20 cap.
> - **Bigger snapshot:** `build_catalog.py --wide laptop` took real laptops from 7 to 12 (2 budget models added) for
>   about $1.00. The goal was 40, at an estimated $0.35: Zap's search rarely returns model pages. Not repeated.
> - **1,800 ILS laptop (live):** "NOT recommended: Vivobook (poor reliability, fails battery/RAM for the stated use).
>   Worth considering: Dell Inspiron 14 at 3,340-3,490 ILS (passes every fit check)."
>
> **Changes against the plan, found in live runs**
> - Haiku sometimes breaks the long contract JSON. One repair turn is tried. Then code rebuilds the data agent's
>   result from the tool results it received (`agents.salvage`), and the result is marked partial.
> - Haiku once copied one model's price onto another. The evidence rule labels that price `estimate`, and an
>   unsourced price never makes a model eligible.
> - A model may call a tool that was not offered in that call. The runtime executes only the tools offered in that
>   call. Research mode offers the web tools only.
> - **No live web research on the Sample catalog.** Its models are fictional, so a web search returns other, real
>   products' prices.
> - Data agents run with thinking off. Their tool list can grow mid-call (the web opens), which invalidates earlier
>   thinking blocks.
> - The recommender returns judgement only, and code fills in all copied facts. This cut its output tokens by about
>   half and removed mis-copying.
> - The pick order is set by code (verdict, then rated first, then score). This avoids a paid revise round.
> - Near misses go up to 2× the budget and are offered as alternatives only if they are rated ≥ 4.0, not
>   poor-reliability, and fail no fit check.
> - Code coverage from the free pre-check (in-budget models plus the next-cheapest models) goes to the scout, so the
>   cheapest fitting model is never left out.
> - One research step can call both specialists. A second step is allowed only if the recommender asks for a
>   specialist that has not researched yet.

Scope: the 5 objectives from the architecture review. Constraints kept:
- **No new infrastructure, frameworks or databases:** stdlib Python, the existing SQLite file and the existing GUI.
- **No new agent.** Travel's combination and feasibility logic goes into deterministic code. An LLM "trip reviewer" is
  listed only as an **optional experiment**, off by default; it is kept only if the evaluation shows it adds value (§5).
- **V1 is preserved and runnable** for side-by-side comparison.

Size key: **S** < 1 h · **M** 1–3 h · **L** 3–6 h of build and test time. API spend is listed separately.

---

## 0. Preserve V1 (S)
| What | How |
|---|---|
| ShopIQ | Tag the current HEAD `v1-baseline` (= 890a1d7). V2 work goes on branch `shopiq/v2`. |
| Travel | Not under git today. `git init`, commit as-is, tag `v1-baseline`. V2 work goes on branch `travel/v2`. |
| Run V1 next to V2 | `git worktree add ../_v1/<system> v1-baseline`. V1 runs on ports **8775 / 8776**, V2 on 8765 / 8766. The Lab Hub stays as it is. |
| Old runs | `runs/` from V1 are kept. V2 runs record `"version": "v2"` in request.json. |

---

## 1. Evidence integrity and validation (L per system)

**Evidence classes.** One field, `evidence`, on every price and claim, with these values:
- `synthetic`: fixture data (today it is mislabelled `connector`);
- `cache`: our SQLite cache, with `retrieved_at` and age;
- `snapshot`: the dated real catalog;
- `estimate`: indicative, with no date-specific offer;
- `live`: a date-specific offer fetched in this run, with URL and `retrieved_at`.

Code assigns the class, never the model. If an agent claims `live` for a value that no tool returned, it is downgraded and flagged.

**Status ladder.**
- `success` only when every *essential* field of the recommended item is known: price, shipping (or "free" stated), stock, source URL; for travel also dates, stops, party size and totals.
- Otherwise the status is `partial (evidence incomplete)`, listing the missing fields.
- Synthetic data is always labelled "synthetic: lab data, not a real offer", whatever the status.

**Deterministic arithmetic.** The model reports raw numbers only. Code computes:
- landed totals;
- party totals (per person × travellers);
- hotel totals (nightly × nights × rooms);
- FX conversion with the Bank of Israel rates already in `fx.py` (today the model converts using rates we hand it).

The validator recomputes these and fails on a mismatch above 1 ILS.

**Unknown shipping is never zero.** `landed_total` becomes `null` and `landed_known: false`.
- The budget check uses item price + "shipping unknown", so the result is *uncertain*, not passed.
- The pick can still be shown, but not as "verified within budget".

### Files and functions
| File | Function | Change |
|---|---|---|
| shopiq `app/tools.py` | `_offer_row`, `_web_fallback` | Stop `shipping or 0`. Return `shipping: null` + `evidence` class (origin fixture → `synthetic`, catalog → `snapshot`, cache → `cache`). |
| shopiq `app/orchestrator.py` | `normalize` | Recompute `landed_total` from price + shipping; null if shipping unknown. Set the evidence class from the tool trace, not the model's text. |
| shopiq `app/orchestrator.py` | `_assemble`, `_finish`, `red_flags` | Status ladder; `missing_evidence` list; "synthetic" banner flag. |
| shopiq `tools/check_shop.py` | `main` | New checks: arithmetic recompute; unknown ≠ 0; evidence class matches the tool trace; claims in `why`/`reason` supported by fields (generalises today's "among rated" check: rated, in stock, free shipping, official importer, lightest, cheapest). |
| travel `app/orchestrator.py` | `_spend`, `_assemble`, new `compute_totals()` | Totals and FX in code. Parse `flight_out`/`flight_back` times. Status ladder. |
| travel `app/agents.py` | `FLIGHT_OPTION`, `HOTEL_OPTION` contracts | Agent reports `price_per_person` + `currency_original` + `amount_original`, `nightly`, times. Totals are filled in by code. |
| travel `tools/check_trip.py` | `main` | Recompute totals and FX; unknown stops, baggage or cancellation stay unknown (FAIL where the field is a hard constraint); evidence class checks. |
| both `app/static/app.js` | `renderPlan` | Evidence chips per class; "evidence incomplete" banner; shipping shown as "unknown", never "0". |

---

## 2. Retrieval quality (M per system)

Today `Ctx.fallback_open()` opens Tier 2 only when **every connector errored**. V2 opens it on **evidence** (table below), as one shared research step inside the lean run budget of §4.

| Trigger | ShopIQ rule | Travel rule |
|---|---|---|
| error | all connectors errored (as today) | same |
| empty | the connector returned 0 rows | 0 flights/hotels for the route or city (Rome today) |
| insufficient | < 3 candidates meet the must-haves and are plausibly within budget (scout), or < 2 in-stock priced offers for a candidate (deal hunter) | < 2 options that meet the hard constraints |
| stale | only `snapshot`, or `cache` older than its TTL | n/a (fixtures are synthetic; flagged) |
| irrelevant | results that do not match the category or the must-haves | wrong route or dates |

**Lean cost design (revised: a private user should pay cents, not dollars, per search).**
Principle: *code fetches, the model judges.* Anything a rule or a parser can do is done in code for free; the model only does what a person would otherwise do by thinking (fit to use, trade-offs, "don't buy this, buy that").

1. **Free feasibility gate before any model call.** Code checks the catalog: how many models meet the must-haves and the budget, and the cheapest price bands. If < 2 fit, the user sees *"Only 1 laptop fits 1,800 ILS; options start at 2,400. Continue anyway / raise budget / relax a must-have?"* - cost $0. This is the step that stops paying for an answer the user could see on a filter page in 10 seconds.
2. **Bigger real snapshot instead of live scraping.** `tools/refresh_snapshot.py` (stdlib, hand-run, robots-respecting, ≤ 1 request/s) collects about 40–60 laptops across all price bands plus dishwashers and fridges from public Zap category pages, with `retrieved_at` + `source_url`. Most questions are answered from it at no web cost.
3. **One shared, small web step - only when the triggers above fire.** Not per agent: the orchestrator runs one research step for the finalists (≤ 3 web searches per run, `web_fetch` `max_content_tokens` 6,000 → 2,000), and all agents read its results. Live-first is **off by default**; a "Check live prices" button runs it for the final 3 only.
4. **Cheaper model where no judgement is needed.** scout / deal-hunter / review-analyst extract and tag data → `claude-haiku-5-5` ($0.10 / $0.50 per M tokens, 20× cheaper than Sonnet). Only the recommender (one call, small structured input) stays on `claude-sonnet-5-5`. The model per agent is one line in a `MODELS` dict, so the evaluation can compare.
5. **Cache first.** The SQLite cache (24 h TTL, evidence `cache`) answers repeat or similar searches without a model or web call.
6. **Leave to the user what is better done by hand.** The final price check and checkout at the store are deep links (Zap compare page, retailer page), not more agent calls. The agents' value is the shortlist, the judgement and the red flags.
7. **Cost is shown before and after.** The run form shows "estimated ≈ $0.05", the result shows the actual cost.

Travel follows the same pattern: the area-guide drops the Athens-only sites for wikivoyage / openstreetmap, and flights/hotels for other cities use the one shared web step (≤ 3 searches) when the fixtures are empty.

**Bounded research:**
- ≤ 3 web searches and ≤ 3 fetches **per run** (not per agent), 2,000 tokens per fetch;
- at most 1 research round per run;
- allowlist and blocked list unchanged (Booking.com, Airbnb, Amazon, AliExpress and eBay are never searched); a new domain is added only after its robots.txt and terms have been checked;
- robots and terms rules unchanged.

**Provenance.**
- Every web-found item keeps `source_url`, `retrieved_at` and `evidence`. These now survive `learn()`, the SQLite cache and `_assemble`.
- A cached web price comes back as `cache` (origin web, age N h), not as fresh.

| File | Function | Change |
|---|---|---|
| both `app/engines.py` | `Ctx.fallback_open`, `Ctx.tool`, `Ctx.record` | Track per-connector outcome (error / empty / n_usable). New `Ctx.research_reason` is set by the trigger table; `fallback.open` events say *why* (shown in Inspector and Architecture replay). |
| both `app/tools.py` | `call_tool` | Return `n_usable` for the request (simple filters: budget, stock, route). |
| shopiq `app/db.py` | `add_offer`, `offers_for` | Keep `evidence` and `source_url` on cached rows; return age. |
| both `app/agents.py` | `tier2_rules` | Prompt text: when and why the web tier is open, what counts as sufficient; agents read the shared research results instead of searching themselves. |
| both `app/tools.py` | `WEB_SOURCES`, `native_web_tools` | Per-run web budget (3 + 3), fetch 2,000 tokens; Travel `places` list made city-neutral. |
| both `app/orchestrator.py` | new `feasibility_gate`, new `research_step` | Free pre-check that asks the user before spending; one shared web step for the finalists. |
| both `app/engines.py` | `run_api` | `MODELS` dict per agent (Haiku for extraction, Sonnet for the recommender); cost estimate before the run. |
| shopiq new `tools/refresh_snapshot.py` | `main` | Hand-run snapshot refresh (≥ 40 laptops), robots-respecting, writes `catalog_real.json`. |

---

## 3. Recommendation quality (L ShopIQ, L Travel)

**ShopIQ.**
- Scores (price / value / rating / brand) move to **code**: `score_candidates` already exists and becomes the single implementation for all engines. Scores are computed before the recommender runs and passed in.
- The recommender's job changes from "apply the rubric" to "judge". Per option it gives:
  - `fit_to_use`: checks derived from the user's stated use, e.g. travel → weight and battery; office → CPU/RAM; gaming → GPU; family dishwasher → place settings. Unknown specs that matter for that use are flagged.
  - `verdict`: `recommended` / `acceptable` / `not_recommended`, with reasons that cite fields.
- **May reject all options.** The result then shows "Best available (not recommended)" next to **"what would be better"**. The scout now also returns `near_misses` (fails one must-have, or ≤ 40% over budget) and the deal hunter prices the cheapest 2, so the recommender can say "+1,700 ILS gets the Inspiron 14 (rated 4.3)".
- The UI separates **Recommended**, **Best available, not recommended** and **No recommendation**.

**Travel.**
- New deterministic `evaluate_combinations()` scores every flight × hotel pair from the top 3 of each:
  - dates compatible: hotel check-in = arrival date, allowing for night arrivals;
  - total within budget, after FX;
  - **usable destination time** = return departure − outbound arrival − transfer and check-in buffers (defaults: 1.5 h airport side, 1 h hotel side, documented);
  - feasibility flags: arrival after 23:00, check-out vs flight time, day-trip-only;
  - fit to purpose (business → central area / short transfer; leisure → interests).
- The best feasible combo becomes the plan. If none is feasible, the result is "no viable plan" plus the closest combo and what would fix it (dates, budget, stops).
- Activities are checked against the usable time windows and opening hours. If any fall outside, the activity-planner is re-delegated with the windows (see §4). The topology stays a parallel fan-out.

| File | Function | Change |
|---|---|---|
| shopiq `app/agents.py` | `CONTRACT["recommender"]`, `score_candidates`, `demo_recommender` | New contract fields (`fit_to_use`, `verdict`, `assessment`, `alternatives`); code-computed scores injected into the Mission. |
| shopiq `app/orchestrator.py` | `mission`, `orchestrate`, `_assemble` | Pass scores + near misses; handle `abstain`. |
| travel `app/orchestrator.py` | new `evaluate_combinations`, `usable_time`; `_assemble`, `_suggest`, `apply_quality_policy` | Combo ranking, feasibility, "no viable plan". |
| both `app/static/app.js` | `renderPlan` | Verdict badges; Travel "combinations considered" table. |

---

## 4. Quality-driven orchestration (M per system)

**Structured assessment** after each pass:
`{"decision": "accept|revise|research_required|abstain", "target": "<agent>", "reason": "...", "request": "..."}`

| Decision | Who decides | Action |
|---|---|---|
| accept | ShopIQ: recommender proposes; code gates must also pass (validator + evidence ladder). Travel: code. | finish |
| revise | validator FAIL, or the recommender's own `revise` | re-delegate the **same** agent with the failing checks named (as today) |
| research_required | recommender (e.g. "no rating for #1: need reviews"; "only 1 in-budget model: need discovery"), or a code trigger (empty / insufficient) | re-delegate the **named specialist** (scout / deal-hunter / review-analyst, or flight / hotel / activity) with a specific research brief and the web tier open, then re-run only the downstream stages |
| abstain | recommender, or code after research is exhausted | finish with status `no_recommendation`; show best available as not recommended |

**Rule:** code gates can only *downgrade* an LLM decision (accept → revise/abstain), never upgrade it.

**Run budget** (a new `Run.limits` object, checked before every agent call and tool call):

| Limit | Value | Today |
|---|---|---|
| agent calls | 8 | 10 |
| re-delegation rounds | 2 (of which ≤ 1 research round) | 2 |
| tool calls per run | 40 | per-agent only |
| web calls per run | 3 searches + 3 fetches (shared) | 2 + 3 per agent, error-only |
| wall clock | 180 s | none |
| estimated cost | **$0.20 hard cap** | none |

Expected cost of a typical live run: **≈ $0.03–0.08** (V1 measured ≈ $0.11). Rough split: 3 Haiku extraction calls ≈ $0.01, 1 Sonnet recommender call ≈ $0.03–0.04, up to 3 web searches ≈ $0.03. A run stopped by the feasibility gate costs $0. All values live in one `LIMITS` dict per lab.

When a limit is hit: stop starting new work, assemble what exists, status `partial (budget: <which limit>)`.

| File | Function | Change |
|---|---|---|
| shopiq `app/orchestrator.py` | `orchestrate`, new `route_assessment`, `Run.__init__` | Replace "re-delegate only the recommender" with routing by `target`; limits. |
| travel `app/orchestrator.py` | `decide_redelegation`, `orchestrate`, `Run.__init__` | Same routing; activity-planner revise with time windows; limits. |
| both `app/engines.py` | `run_api`, `run_claude_code` | Report running cost to `Run`; respect the wall clock. |
| both static `inspector.js`, `arch.js` | | Show each assessment, its target and its reason as a step; replay shows the research loop. |

---

## 5. Evaluation (M)

`eval/run_eval.py` (one per lab, stdlib) runs a fixed scenario set through the HTTP API of a given server, so it works against **V1 (8775/8776) and V2 (8765/8766)** with no code shared.

**Comparisons:**
1. **V2 multi-agent vs V2 single-agent** (shop-solo / trip-solo), with the same tools, allowlist, limits and cache state.
2. **V1 vs V2 multi-agent** on the same scenarios.

**Metrics per run** (written to `eval/results.csv`, summarised in `eval/REPORT.md`):

| Metric | How measured |
|---|---|
| Evidence accuracy | % of displayed prices and claims traceable to a tool result with the correct class (deterministic, from trace + final) |
| Constraint compliance | validator checks passed / total (deterministic) |
| User usefulness | 1–5 rubric: right answer to the need, honest about gaps, actionable alternative. Graded by an **LLM judge** (1 call per result, rubric and rationale stored), plus a column for the user's own score. |
| Cost, tokens, latency | from run metrics (cost with and without cache) |
| Graceful failure | expected outcome reached on the fault scenarios (yes/no) |

**Conditions documented** in the report header:
- engine and model;
- tool allowlists per architecture;
- per-agent and run limits;
- cache cold or warm (the cache is cleared before each batch by default);
- date of the real catalog snapshot.

**Scenarios** (ShopIQ 8, Travel 8):
- the existing presets that matter;
- new cases:
  - ShopIQ: tight 1,800 laptop, travel laptop with unknown weight, unknown shipping, stale snapshot only, all options poor;
  - Travel: Rome (no fixture → research), night arrival, business trip with activities outside usable time.

**Spend estimate:**
- (8 + 8) scenarios × 2 architectures × V2 + 16 × V1 multi ≈ **48 live runs ≈ $5–6**, plus judge calls ≈ $0.30;
- 1 run per scenario, no repeats; repeats would multiply this.

---

## Agent and skill changes

### ShopIQ
| Agent / skill | Change |
|---|---|
| product-scout / `product-scout` | Add a **coverage check**: report how many candidates meet the must-haves and are plausibly in budget. If < 3, discover models on allowlisted spec/deal sites (bounded). Return `near_misses` with the one reason each misses. Never guess specs; unknown specs that matter to the stated use are listed. |
| deal-hunter / `deal-hunting` | Report raw `price`, `shipping` (number, `0` only when "free" is stated, else null), currency. **Do not compute** landed totals. Research when < 2 in-stock priced offers or only a snapshot. Price the cheapest 2 near misses. |
| review-analyst / `review-analysis` | Broaden from "summarise the rating" to **quality evidence for this use**: rating + count + source, use-relevant pros/cons, known defects, confidence (low/med/high, with why). Research reviews when there is no rating (bounded). |
| recommender / `recommendation` | Receives code-computed scores. Judges `fit_to_use`, gives a `verdict` per option, gives alternatives, and returns the **assessment** (accept / revise / research_required + target / abstain). May reject all. Every claim cites a field; the validator checks this. |
| shop-solo | Same input facts, tools and output contract, so the single-vs-multi comparison is fair. |

### Travel
| Agent / skill | Change |
|---|---|
| flight-searcher / `flight-search` | Report times (depart/arrive local), `price_per_person`, original currency and amount. Totals and FX are done by code. Return the top 3 that meet the hard constraints. Evidence class per offer. |
| hotel-searcher / `hotel-search` | Report `nightly`, nights, rooms and original currency; check-in/out times if stated; area fit to purpose. Top 3. |
| activity-planner / `activity-search` | Accept `usable_windows` per day when given (re-delegation). Never schedule outside opening hours or windows. Mark `estimate` for unpriced items. |
| area-guide / `area-guide` | Evidence classes only. |
| trip-solo | Contract aligned with the multi-agent version. |
| *(optional experiment)* trip-reviewer | A no-tool LLM judge of purpose fit, **off by default**. Kept only if the evaluation shows a usefulness gain larger than its cost; otherwise dropped. |

---

## Regression tests (stdlib `unittest`, Demo engine = free and deterministic)

New `tests/` folder per lab. Run with `python -m unittest`.

| # | Test | Expect |
|---|---|---|
| T-1 | Offer with shipping null | `landed_total` null, budget check "uncertain", status not `success` |
| T-2 | Agent reports landed 1,690 for price 1,600 + shipping 50 | code corrects to 1,650; validator FAIL on the original |
| T-3 | Hotel nightly 550 × 3 nights reported as 1,500 | corrected to 1,650; FAIL logged |
| T-4 | Web price 300 EUR | converted by code with the BoI rate; the model's conversion is ignored |
| T-5 | Reason claims "rated / in stock / free shipping / official importer / cheapest / lightest" when the data does not support it | validator FAIL "unsupported claim" |
| T-6 | Fixture offer | evidence `synthetic`; UI banner present |
| T-7 | Agent says `live` without a tool result | downgraded + flagged |
| T-8 | Unknown stops with max_stops = 1 | FAIL (as today, kept) |
| T-9 | Connector returns empty (Rome) | shared research step runs with reason "empty"; ≤ 3 searches per run |
| T-9b | 1,800 ILS laptop, 1 model fits | feasibility gate asks the user before any model call; cost $0 |
| T-9d | Run estimate exceeds $0.20 cap | stops with `partial (budget: cost)` |
| T-9c | `refresh_snapshot.py` on a saved HTML page | rows parsed with `source_url` + `retrieved_at`; no network in the test |
| T-10 | Connector returns 1 usable result | fallback opens "insufficient" |
| T-11 | Demo engine, connector returns 5 usable results | fallback stays closed (Demo is offline) |
| T-12 | Blocked domain in web results | dropped, never shown as an offer |
| T-13 | Only one candidate, poor reliability | verdict `not_recommended`, alternatives present, status `no_recommendation` |
| T-14 | Recommender returns `research_required`, target review-analyst | only the review-analyst + recommender re-run; scout and deals are reused |
| T-15 | Activities outside usable time | activity-planner re-delegated with windows; final plan feasible |
| T-16 | Night arrival (00:30) | hotel night check, feasibility flag |
| T-17 | Tool-call cap / wall clock / cost cap hit | status `partial (budget: …)`, no further agent calls |
| T-18 | Cache hit on a web-origin price | evidence `cache`, origin web, age shown |
| T-19 | Injection text in tool data (existing) | still ignored and flagged |
| T-20 | All V1 Demo presets | same outcome class as V1, or a documented intentional change |

## Acceptance criteria
1. All tests T-1…T-20 pass on the Demo engine in both labs, and the V1 Demo presets still behave as documented.
2. No displayed number is computed by a model: every total in `final.json` is recomputed by code and the validator agrees.
3. No result says `success` while an essential field is unknown; every price shows its evidence class.
4. The Rome trip and the 1,800 ILS laptop trigger bounded research, visible in the Inspector with its reason. The real snapshot has ≥ 40 laptops across price bands. A typical live run costs ≤ $0.10 and never more than $0.20, shown in the UI.
5. ShopIQ can return "no recommendation" with best-available and a concrete better alternative. Travel picks a feasible flight+hotel combo or says why none exists.
6. Re-delegation reaches the specialist named in the assessment; the run limits are enforced and visible.
7. `eval/REPORT.md` compares V2 single vs multi and V1 vs V2 on all 7 metrics, with the conditions documented.
8. No new dependency, no new service, no new agent (unless the optional experiment is justified by the report).

## Effort summary
| Objective | ShopIQ | Travel |
|---|---|---|
| 0 Baseline | S | S |
| 1 Evidence integrity | L | L |
| 2 Retrieval | M | M |
| 3 Recommendation | L | L |
| 4 Orchestration | M | M |
| 5 Evaluation (shared design) | M | M |
| Tests | M | M |

**Totals:**
- Roughly 1,500–2,000 changed lines across both labs.
- Build order: **ShopIQ first** (it has the recommender, so all 5 objectives show there), then Travel.
- API spend (lean design): ≈ $1 for live smoke checks while building, plus ≈ $3–4 for the evaluation batch (≈ 48 runs × ≤ $0.08, plus the judge). Hard ceiling: 48 × $0.20.
