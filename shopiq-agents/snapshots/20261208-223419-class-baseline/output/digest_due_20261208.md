# ShopIQ Deal Watcher - digest due_20261208 (wake-20261208-180729)

## Alerts
- CAP: the refresh search for **W-30c47b** (run 20261208-180737-9b66) hit the pipeline run limit (cost $0.2) and ended partial, so there is no fresh price to compare. No deal reported.
- Odd: watch_check.py says add_watch was "already proposed on 2026-12-09", which is a day after this run (2026-12-08). Please check the date stored in the watch state.

## Deals
- **W-58922f** (laptop, ram_gb >= 8, up to 3,500 ILS, sample catalog): **new fit** - Dell Inspiron 14 D14-F2 (L2) at **3,490 ILS**, inside the budget, shipping known. Last time: no usable offers. Recommender: **recommended**; run status success. Draft message: `output/drafts/wake-20261208-180729_W-58922f.md` (not sent). Run 20261208-181010-1266.
  - Note: night 1 reported a different pick for this watch (Acer Aspire 5 AC-F6, 3,290 ILS, acceptable). Today's fresh search picked the Dell instead, and the script compares against the baseline ("no usable offers").

## Waiting for you
- **W-ac850f** (laptop, 16 GB RAM, <= 1.6 kg, 13-15.6", 2,800 ILS): the last search stopped at the feasibility gate - 0 of 4 matching models fit 2,800 ILS; 3 options start from 4,300 ILS; 'weight_kg <= 1.6' excludes 3 of 8 models. Continue anyway, raise the budget, or relax a must-have?
- **W-9d6c54** (dishwasher, 60 cm, >= 13 settings, <= 46 dB, 3,000 ILS): no model met the must-haves last time. Relax one of: width_cm = 60, place_settings >= 13, noise_db <= 46?

## No change
- **W-30c47b** (laptop, 1,800 ILS): the refresh search ended partial at the cost limit, so there is nothing to compare. Baseline is still Lenovo IdeaPad Slim 3 15IRU8 at 1,429.
- **W-a7c4df** (laptop, 1,800 ILS, sample): the refresh search again found only Asus Vivobook 14 A14-F4, which is **not recommended** (poor reliability, fails the battery and RAM checks). No deal.

## Numbers
Events in 5 | duplicates 0 | quarantined 0 | proposed 2 | escalated 2 | done 0 (shadow mode) | full searches 3 of 3 | no SIMULATED or SYN rows.
