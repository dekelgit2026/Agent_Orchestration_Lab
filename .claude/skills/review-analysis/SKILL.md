---
name: review-analysis
description: Procedure for summarising quality evidence per model for the stated use.
---
1. review_lookup(model) for each candidate. Tier 2 (research mode or if it fails): zap.co.il, notebookcheck.net, rtings.com,
   techradar.com, tomsguide.com (pcmag.com removed: it blocks Anthropic's crawler).
2. Record rating (1-5), review count, reliability (good/mixed/poor/unknown), source.
3. For the stated use: up to 2 pros, 2 cons and known defects that the source mentions. Nothing found -> empty lists.
4. Confidence: high (100+ reviews, consistent), medium, low (fewer than 30 reviews or one source). No data -> rating "unknown".
