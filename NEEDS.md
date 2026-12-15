# NEEDS: ShopIQ + Deal Watcher, live

Orchestration: ShopIQ search and the nightly Deal Watcher, as one app (`service/`). Date: 16 Dec 2026

## Accounts
| Service | Why | Free or paid | Card? | Status |
|---|---|---|---|---|
| GitHub | code home, tests | free (public repo) | no | ready, branch `go-live` |
| Render | hosts the address | free web service; 750 free hours a month are shared by the whole workspace | not for the free plan | account exists |
| n8n Cloud | nightly timer and emails | trial, or the existing plan | no for the trial | account exists |
| Claude Console | model calls | not used in this version | - | later |

## Keys and tokens (names only, never values)
| Name | Who uses it | Where it is typed | Expires |
|---|---|---|---|
| RUN_TOKEN | whoever may call `/run` | Render + n8n credential | rotate monthly |
| ANTHROPIC_API_KEY | the summary line only | empty for now = mock | - |
| Gmail sign-in | n8n sends the digest to the owner | n8n credential | remove by hand |

## Data access
| System | Reads / writes | Sandbox? |
|---|---|---|
| ShopIQ sample and dated catalog | read | yes, no live prices |
| Deal Watcher memory (watchlist, prices seen) | read and write, on the host's disk | erased on every restart |

## Trigger and output
Trigger: n8n, once a night. Output: an email to the owner only. Autonomy level: 1 (propose). Shadow mode: ON.
