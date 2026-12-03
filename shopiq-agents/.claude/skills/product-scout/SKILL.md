---
name: product-scout
description: Procedure for turning a shopping need into candidate models with specs.
---
1. Check inputs: category, need text, must-haves (structured), preferred brands. Missing category/need -> needs_input.
2. catalog_search(category). If it errors or is empty -> Tier 2 web on approved spec sites (manufacturers, notebookcheck, zap).
3. For each model, check every must-have against its specs. Unknown spec = not met. Reject failures with the reason.
4. Keep 3-6 models that meet all must-haves: always Mission.coverage.in_budget_models and next_cheapest_models first,
   then preferred brands.
   Do not filter by price.
5. Coverage: say how many models meet the must-haves; list specs that matter for the stated use but are unknown.
6. For web-found models create model_id "web:<brand>-<model>" (lowercase, dashes) and include source_url.
