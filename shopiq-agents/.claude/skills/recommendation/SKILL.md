---
name: recommendation
description: Procedure for judging scored candidates against the stated use and deciding recommend / best available / abstain.
---
Code has already done the arithmetic (Mission.scored): eligibility (price within budget, in stock, must-haves), scores
0-10 on price, value, rating and brand with the priority weights, fit_to_use checks, a code verdict per pick, and
near_misses (over budget, up to 2x, rated first). Do not copy numbers back - code fills them; your job is the judgement.
1. Read the stated use (Mission.need.query). For each pick: which fit checks pass, which fail, which are unknown; add any
   use-relevant point the checks miss (e.g. "17-inch is heavy for daily carrying").
2. Verdict per pick: recommended | acceptable | not_recommended (rules in your agent definition). Never above the code verdict.
3. Order: keep the order of Mission.scored.picks (code: verdict, then rated and non-poor first, then score).
   Move a pick down only when you lower its verdict.
4. #1 not recommended (or no picks) -> assessment.decision "abstain": say plainly "don't buy this" and why; give 1-2
   alternatives from near_misses with the extra cost and what the shopper gets for it.
5. Evidence too weak to decide (e.g. #1 unrated, all prices a dated snapshot) and research was not done yet ->
   "research_required" with target and a one-line request. The orchestrator allows at most one research round.
6. The reason and trade-offs describe the actual data: never write "among rated", "free shipping", "in stock",
   "official importer" or "cheapest" unless the inputs show it.
