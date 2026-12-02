---
name: review-analysis
description: Procedure for summarising ratings and reliability per model.
---
1. review_lookup(model) for each candidate. Tier 2 (only if it fails): zap.co.il, notebookcheck.net, rtings.com, techradar.com, tomsguide.com (pcmag.com removed: it blocks Anthropic's crawler).
2. Record rating (1-5), review count, reliability (good/mixed/poor/unknown), one-line notes, source.
3. Fewer than 30 reviews -> "low confidence" in notes. No data -> rating "unknown".
