# n8n plan: ShopIQ Deal Watcher

n8n does what happens around the run. The app keeps the agents, rules, caps and memory.

| Step | n8n node | Setting |
|---|---|---|
| 1 | Schedule Trigger (and a manual trigger for tests) | once a night |
| 2 | HTTP Request "Wake the app" | GET `<address>/healthz`, timeout 90 s, retry allowed (free) |
| 3 | HTTP Request "Run Deal Watcher" | POST `<address>/run`, body `{}`, Header Auth credential `X-Run-Token`, timeout 120 s, **no retry**, do not stop on an error status, return the status code |
| 4 | IF "Did it work?" | status code is 200 |
| 5 yes | Gmail "Email the digest" | to the owner only: summary, deals, waiting for you |
| 5 no | Gmail "Email an alert" | to the owner only: status code, no details |

An empty body `{}` means: check every watched search. Price events can be added later as `{"events": [...]}`,
with the columns of `shopiq-agents/nights/night_1.csv`.

By hand, never through Claude: the `X-Run-Token` credential, the Gmail sign-in, the owner's address.

Use one timer only: keep the GitHub `nightly-run` job off while n8n runs the watcher.

Done when: one normal email, one failure email, and the run shows on `/status`.
