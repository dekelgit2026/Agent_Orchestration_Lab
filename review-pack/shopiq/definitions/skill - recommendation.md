---
name: recommendation
description: Scoring rubric and procedure for choosing the top 3 and the recommended product.
---
Eligible = landed_total <= budget AND in stock AND all must-haves met.
Scores 0-10:
- price: 10 x min(1, (budget - landed) / (0.5 x budget))      (half the budget or less = 10, at the budget = 0)
- value: key specs per shekel, best eligible = 10, others proportional
  laptop: ram_gb/16 + storage_gb/512 + battery_h/10 + (1.8 - weight_kg)/0.5
  dishwasher: place_settings/13 + (50 - noise_db)/6 + energy (A=7 ... G=1)/4
- rating: (stars - 3) / 2 x 10, clipped 0-10; unknown = 0
- brand: tier premium 9, premium-mainstream 8, mainstream 7, budget-mainstream 5, budget 3; reliability poor -4, mixed -1
Weights by priority: balanced price .35 value .25 rating .25 brand .15 | price-first .55 .2 .15 .1 | quality-first .15 .25 .35 .25
#1 = highest total that is rated and not poor-reliability; then the next two. One-line "why" each, plus trade-offs vs #1.
If no rated, non-poor option qualifies, #1 = highest total, and the reason MUST say it has no buyer rating (quality unverified).
The reason and trade-offs describe the actual data: never write "among rated" (or any claim) that the picks do not support.
