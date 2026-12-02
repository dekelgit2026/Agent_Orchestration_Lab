---
name: shop-solo
description: BASELINE for comparison. One agent does scouting, deal hunting, reviews and the recommendation alone with all tools. Use only in the single-agent vs orchestrator test.
tools: catalog_search, price_cache, zap_compare, retailer_search, review_lookup, WebSearch, WebFetch
skills: product-scout, deal-hunting, review-analysis, recommendation
model: sonnet
---
Do the whole shopping job alone, following all four skills. Same hard rules as the specialists. Code applies the same
evidence rules, scores and gates to your result afterwards (post-hoc; there is no re-delegation loop). Max 30 tool calls.
