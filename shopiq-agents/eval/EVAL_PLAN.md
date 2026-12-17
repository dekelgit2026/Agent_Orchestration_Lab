# ShopIQ real-world eval

**Question it answers:** is a ShopIQ search worth using instead of a manual search on Zap and the store sites?
The older eval (`tools/score_cases.py`, 10 made-up cases) proves the agents follow the rules. It never compared
answers with the real market. This one does.

## The cases (`eval/cases.csv`)
21 real needs across laptops, dishwashers and fridges: different budgets, must-haves, priorities and source choices.
The 8 marked `core = yes` are the minimum set; run those first.

## Step 1: the manual answer (you, once per case)
For each case, search the way a careful shopper would: Zap plus the store sites, **about 10 minutes, with a timer**.
Fill in these columns in `cases.csv`:

| Column | What to write |
|---|---|
| `manual_best_model` | The model you would buy (brand + model code, as on Zap) |
| `manual_best_price` | Its best in-stock price, ILS, including shipping if stated |
| `manual_best_store` | The store with that price |
| `manual_url` | The page where you saw it |
| `manual_minutes` | How long it took |
| `acceptable_models` | Other models you would also accept, separated by `;` (model codes) |
| `manual_notes` | Anything odd (out of stock, a trap, a better model outside the budget) |

Do this **before** looking at ShopIQ's answer for that case, so ShopIQ does not shape your choice.

## Step 2: run ShopIQ on every case
```
python tools/run_eval.py                      # Demo engine, live prices, $0 (about 15 s a case)
python tools/run_eval.py --core               # only the 8 core cases
python tools/run_eval.py --engine api         # Claude API: costs money (capped per run); announce it first
python tools/run_eval.py --offline            # no network: catalog snapshot prices only (for comparison)
```
Results go to `eval/results/<date>_<engine>.csv` (one row per case) and `eval/results/<date>_<engine>.md` (the summary).
The script needs no answers from step 1. When they exist, it also scores against them.

## Step 3: price check after a delay (does the price hold?)
```
python tools/run_eval.py --recheck eval/results/<file>.csv
```
Reads each top pick's price again from the same source a few hours or a day later. Fills in `price_held`.

## What is scored

| Metric | How | Target |
|---|---|---|
| **Must-haves met** | every pick meets every hard rule (code) | **100%**, no exceptions |
| **Validator pass** | `check_shop.py` passes on the run | 100% of runs with picks |
| **Answer rate** | the run gives at least one pick (or correctly says none fits) | ≥ 90% |
| **Live evidence** | top pick's price read today (not a snapshot or estimate) | ≥ 90% |
| **Source coverage** | finalists with an offer from a direct store, not only Zap | report it (no target yet) |
| **Hit@3** | the manual best, or an acceptable model, is in ShopIQ's top 3 | ≥ 60% to start |
| **Price gap** | (ShopIQ top pick price − manual best price) ÷ manual best price | median ≤ +5% |
| **Beat or match** | ShopIQ's top price ≤ manual best + 2% | report it |
| **Price held** | the recheck price equals the reported price | ≥ 90% |
| **Time** | seconds per ShopIQ search vs `manual_minutes` | report it |
| **Cost** | $ per search (0 on Demo) | ≤ $0.18 on the Claude API |

**ROI line:** a search is worth it when it meets the must-haves 100% of the time, its price is close to the manual best
(gap ≤ 5%), and it takes seconds instead of the 10 manual minutes. The nightly Deal Watcher adds what a manual search
cannot: someone checks again every night.

## Known limits going in (so the eval does not surprise anyone)
- 3 categories only (laptops, dishwashers, fridges), 382 models from Zap's popular lists.
- Laptop scoring counts memory, storage, battery and weight, not CPU/GPU power (case L4 tests this).
- Direct stores match only exact model codes; stores often sell their own variants (case L8 tests this).
- KSP, Payngo and Shekem are reached only through Zap. No international stores yet.
- "Recommended" needs a buyer rating; most models have none, so expect "acceptable".

## When to rerun
After every change to sources, the catalog, scoring or prompts. Same cases and the same manual answers, so results
compare over time. Refresh the manual answers about once a month (prices move).
