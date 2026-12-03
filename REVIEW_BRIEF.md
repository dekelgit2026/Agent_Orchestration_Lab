# Review brief: two multi-agent orchestrations (travel planner, shopping advisor)

## What I want from you (the reviewer)
Give constructive, specific criticism of the **results** these agent systems produce and of the **agent design**
(definitions, prompts, tools, data sources, orchestration, validation) that produced them.

The user's verdict, as a consumer (not as the architect): **the results are disappointing.**
- One agent goes out and searches its (limited) sources.
- The others do not really act as judges. They do not analyse the deals, the results, or how well they match the request.

Please test two hypotheses and tell us which one is true (or both, or neither):
- **(a) Retrieval is too small or limited:** catalog, connectors and web access give the agents too little to choose from.
- **(b) Filtering and analysis are too superficial:** the agents pass data along and apply formulas instead of judging
  fit-to-need, value and risk, or proposing better alternatives.

For each finding give:
- what you saw (cite the run id and file);
- why it hurts the user;
- the concrete change (which prompt, tool, data source, contract or orchestration step);
- its priority.

Finish with the top 5 changes that would most improve what a real shopper or traveller gets.

## The two systems
Both are local Python labs. The orchestrator is **code**: a deterministic workflow, not an LLM.

The agents are Claude models (`claude-sonnet-5-5` via the Anthropic API). Each agent gets:
- a system prompt, built from its agent definition, its skill, a JSON output contract and the source rules;
- an allowlist of tools;
- a tool-call limit.

After the agents run, a deterministic validator script checks the result. On FAIL, the orchestrator re-delegates only the failing agent (max 2 rounds).

**ShopIQ (shopping)** is a staged pipeline:
1. product-scout (catalog) →
2. deal-hunter (Zap price comparison + Israeli retailers) **in parallel with** review-analyst →
3. recommender (no tools; scores price / value / rating / brand with a fixed rubric) →
4. validator → top 3 + "the one to buy".

**Travel planner** is a flat parallel fan-out:
- flight-searcher, hotel-searcher and activity-planner run in parallel, each with a share of the budget;
- area-guide describes what is near the chosen hotel;
- then the validator runs and the plan is assembled.

**Source tiers (both):**
- **Tier 1 = local "connectors"** that read fixture files.
- **Tier 2 = real web search and fetch**, limited to an allowlist of domains. Code unlocks it only after **every** Tier-1 connector of that agent has *errored*.
- Some sites are never searched because their terms forbid robots: Booking.com, Airbnb, Amazon, AliExpress, eBay. They are given to the user as manual links instead.

## Data the agents can see (important for hypothesis a)
| System | Source | Size | Real? |
|---|---|---|---|
| ShopIQ | sample catalog | 16 models (8 laptops, 8 dishwashers) | **synthetic** (real brands, made-up models "-F#") |
| ShopIQ | sample offers / reviews | 23 offers / 15 review summaries | **synthetic** |
| ShopIQ | real catalog snapshot | 22 models (7 laptops, mostly gaming; 6 dishwashers; 9 fridges) | real, from public Zap pages on 2 Dec 2026; prices are a dated snapshot; ratings mostly missing |
| Travel | flights / hotels / activities | 1 route (TLV-ATH, 7 flights), 7 Athens hotels, 10 Athens activities | **synthetic** |

So:
- any travel destination other than Athens returns nothing from Tier 1;
- an *empty* result is not an *error*, so Tier 2 web search never opens (see the travel runs to Rome);
- a 1,800 ILS laptop request has exactly one model under budget in each ShopIQ catalog, so the "top 3" is decided before any agent runs.

## What is in this pack
- `REVIEW_PACK.md` holds everything in one file to paste:
  - per system: the orchestrator contract, each agent's **exact system prompt**, the tool allowlists, the source policy;
  - per run: the request, each agent's output, the final result and the validator output.
- Raw files are in `shopiq/` and `travel/`:
  - `definitions/` (agent and skill markdown);
  - `runtime_setup.json` (prompts, tool schemas, scoring weights);
  - `code/` (orchestrator, agents, tools, engines, validator);
  - `runs/<id>/` (each agent's JSON, `agent_runs.json` with turns and tool calls, and the validator output).
- All runs used the live model (Claude API). Demo-engine runs (scripted, no model) are excluded.

## Questions worth answering
1. Should the scout or the recommender push back when the request is barely satisfiable? For example, only one laptop fits a 1,800 ILS budget and it has poor reliability or no rating. It could say "don't buy this; with 1,700 more ILS you get X" instead of recommending the only option.
2. Is the fixed scoring rubric (price / value / rating / brand weights) the right job for an LLM agent? Or should the recommender reason about fit-to-need: light for travel, use case, total cost of ownership?
3. Should "no results" trigger the web tier, as well as "connector error"?
4. Are the agents' output contracts too narrow? They capture data fields, but not judgement: fit score, deal quality vs market, risks, alternatives.
5. Is the validator checking the right things? Today it checks prices copied, budget, must-haves and evidence, but not whether the answer is *good*.
6. What would a reviewer or "judge" agent (or an LLM-as-judge eval) need to see to grade usefulness for the user?

## Builder's own diagnosis (optional: delete this section for a blind review)
- **(a) is clearly true.** The data is tiny and mostly synthetic. Travel covers one city. ShopIQ's real snapshot has 7 laptops, almost all gaming.
- **(b) is also true by design.** The analysing agents were scoped as extract-and-score:
  - the review-analyst summarises a rating;
  - the recommender applies a rubric;
  - the validator checks consistency.

  No agent is asked "is this a good choice for this person, and what would be better?"
- The tier-2 trigger (error only, not empty) means the agents rarely get to search the real web.
