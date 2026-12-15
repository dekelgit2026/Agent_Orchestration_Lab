# NEEDS: what this orchestration needs to run on its own

Orchestration: ______________________   Owner: ________   Date: ________

## Accounts
| Service | Why | Free or paid | Card? | Created by me |
|---|---|---|---|---|
| GitHub | code home, tests, nightly trigger | free | no | [ ] |
| Render | hosts the URL | free web service | maybe ($1 verify, reversed) | [ ] |
| Claude Console | model calls | pay as you go, I set a cap | yes | [ ] |
| n8n | workflow + MCP (trial) | 14-day trial | check | [ ] |

## Keys and tokens (NAMES only. Never values.)
| Name | Owner | Scope | Cap | Expires | Lives in |
|---|---|---|---|---|---|
| ANTHROPIC_API_KEY | me | this app only | $__ | ____ | Render env + local .env |
| RUN_TOKEN | me | who may call /run | n/a | rotate monthly | Render env + GitHub secret |
| DESK_URL | me | nightly workflow | n/a | n/a | GitHub secret |

## Data access (sandbox first)
| System | What it reads/writes | Least privilege | Sandbox ready |
|---|---|---|---|

## Trigger and output
Trigger: ____________  Output goes to: ____________  Autonomy level (0-4): __  Shadow mode: ON

## Claude connections (run /preflight)
| Connection | Needed | Tools load? |
|---|---|---|
| GitHub | yes | [ ] |
| Render | optional | [ ] |
| n8n | trial step | [ ] |

## Preflight result
(written by the preflight skill: names and PASS/FAIL only)
