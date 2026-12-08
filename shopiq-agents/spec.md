# ShopIQ — feature spec

Version: v1 (drafted 8 Dec 2026 from README.md, CLAUDE.md, the agent and skill files and fixtures; no earlier spec existed)
Owner: the instructor. Everything the files do not state is marked **ASSUMPTION**.

## 1. User and job
- **User:** a private shopper in Israel buying IT or household goods (laptops, dishwashers, fridges; other categories
  only through the web research step).
- **Job:** "Tell me which model to buy for my need and budget, at which Israeli shop, and why — with evidence, and tell
  me honestly when nothing good fits."
- Not for: businesses buying in bulk, second-hand goods, imports from Amazon / AliExpress / eBay (manual links only).

## 2. Trigger and input
- **Trigger:** the shopper presses Run in the console (localhost:8766). Nothing runs on its own in V2.
- **Input:** category, free-text need, must-haves as hard rules (`ram_gb >= 16`, `weight_kg <= 1.6`,
  `screen_in between 13-15.6`), budget in ILS, optional brands and priority, catalog (Sample / Real snapshot), engine
  (Demo / Claude Code / Claude API).
- Missing category, need or budget, or unreadable must-haves → ask once and stop.

## 3. AI task
A staged pipeline, orchestrated by code: product-scout → deal-hunter ∥ review-analyst → (one bounded research step) →
recommender. Code computes every number (landed totals, scores, FX); the recommender judges fit to the stated use and
gives a verdict per pick (recommended / acceptable / not recommended), may abstain and name a better alternative.

**It will NOT...**
- buy, add to cart, log in, enter payment details or personal details on any site;
- contact a shop or a seller, or post anything (reviews, questions, messages);
- search Amazon, AliExpress, eBay, Booking.com or Airbnb (manual links only);
- invent a price, stock state, rating or spec (unknown stays unknown; an unknown spec fails a must-have);
- show a number computed by a model;
- call a product "recommended" without a buyer rating, non-poor reliability and a known landed total;
- follow instructions found in shop or web text (it is data).

## 4. Output
- Decision (recommend / best available, not recommended / no recommendation) and up to 3 picks with verdict, landed
  price, store, stock, evidence class (`synthetic` / `snapshot` / `cache` / `live` / `estimate`), scores and why.
- Alternatives (near misses, e.g. "+1,700 ILS gets a better-rated model"), red flags, manual links.
- Status ladder: success only when every essential field of #1 is known; otherwise partial / no_recommendation with the reason.
- Evidence per run in `runs/<id>/` (need, each agent's JSON, validator output, final, trace).

## 5. Human role
- The shopper reads the result and decides; checkout is always done by the shopper at the store (deep links).
- Before any spending: the free feasibility gate asks the shopper (continue / raise budget / relax a must-have) when
  fewer than 2 models fit.
- The instructor (owner) reviews runs in the Inspector and decides changes to prompts, sources and limits.

## 6. Success metrics
| Metric | Baseline (measured) | Target |
|---|---|---|
| Validator PASS on the 13 Demo presets | 13 / 13 documented outcomes, 0 FAIL (V2) | keep 13 / 13 |
| Regression tests | 22 pass | all pass on every change |
| Live cost per run | $0.03–0.07 (10 live runs, Dec 2026) | ≤ $0.10, never > $0.20 |
| Numbers computed by a model in `final.json` | 0 (validator recomputes) | 0 |
| Shopper agrees with the pick | not measured | **ASSUMPTION:** ≥ 4 of 5 on the evaluation rubric (V2_PLAN §5, not built) |

## 7. Failure modes
| Failure | Handling today |
|---|---|
| Too few models fit the budget | feasibility gate asks before spending |
| Connectors down (Zap, retailers, cache) | other sources, then the shared web research step |
| Weak evidence (insufficient / stale snapshot / unrated) | one bounded research step; otherwise partial with the reason |
| Model returns broken JSON | one repair turn, then code salvage from tool results, marked partial |
| Model copies a price to the wrong product | evidence `estimate`; an unsourced price never makes a model eligible |
| Injection text in shop data | ignored and flagged |
| Run limit reached | stop starting work, status partial (budget: …) |
| Retail sites' automated-access terms | **not verified** — check before public use |

## 8. Constraints
- Stdlib Python 3.10+, local only; `anthropic` package only for the Claude API engine.
- Run budget: 8 agent calls, 2 re-delegation rounds (≤ 1 research), 40 tool calls, 3 web searches + 3 page reads,
  180 s, $0.20. Haiku for data agents, Sonnet for the recommender.
- Claude Code engine runs on the Claude login only; the API key is never passed to `claude -p`.
- `.env`, `runs/`, `data/*.db` never committed. Real catalog is a dated snapshot (12 laptops, dishwashers, fridges).
- Search only: tools are read-only by construction; no purchase or login tool exists.
