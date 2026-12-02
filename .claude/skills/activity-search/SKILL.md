---
name: activity-search
description: Procedure for finding destination activities from up to 5 approved sources.
---
Allowed sources (fill after testing; max 5): official tourism board site; a major guide site; a ticketing marketplace page; a local events calendar; one map/reviews page. Read-only.

Loop
1. Check inputs: destination, dates, travelers, interests, pace, activities budget.
2. Search each source once, text only (WebSearch/WebFetch first, browser only if a page needs rendering).
3. Keep items open on the trip dates. Unknown hours -> unknown.
4. Remove duplicates across sources. Note which sources agree.
5. Group by day, max 3 per day, order by location.
6. Check the sum of known prices vs budget. Stop.
