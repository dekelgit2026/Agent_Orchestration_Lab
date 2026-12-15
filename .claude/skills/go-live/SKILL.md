---
name: go-live
description: Take the student's orchestration from "works in Claude" to "runs on its own URL outside Claude". Use when the student says "make this orchestration operational", "go live", or "deploy this". Interviews first, lists what is needed, flags pain points, then builds with the student's approval at each gate.
---

# /go-live: make this orchestration operational

You are the build partner, not the owner of the keys. The student owns accounts, secrets and the decision to spend money. Never ask for a secret value in chat, never print one, never commit one.

## Step 1: Understand the orchestration (ask, do not assume)
Read the repo (README, spec.md, layer kit, agents/skills). Then confirm in 5 short questions, one message: what triggers it (schedule, webhook, human)? what it reads (which systems, which fields)? what it may do to the outside world and at which autonomy level (0-4 from Meeting 9)? where its output goes (email, sheet, ticket, channel)? what must never happen? Reuse answers already in spec.md section 9.

## Step 2: Produce NEEDS.md (use templates/NEEDS.md)
A plain list the student can tick, grouped:
- **Accounts**: each service, why, free or paid, card needed, who creates it.
- **Keys and tokens**: NAME only, owner, scope, cap, expiry. Where it goes (local `.env`, Render dashboard, GitHub Actions secret). The student creates and pastes these themselves.
- **Data access**: sandbox or test data first. Name every external system (CRM, mailbox, sheet) and the least privilege it needs (read-only where possible).
- **Trigger and output**: how it will be called (nightly GitHub Action, n8n workflow, manual button) and where results appear.
- **Connectors in Claude**: which of GitHub / Render / n8n are needed; run the `preflight` skill.
Stop. Ask the student to approve NEEDS.md before building.

## Step 3: Pain points (use templates/PAINPOINTS.md), fill in for THIS orchestration
For each row write: risk, how it would show up, the guard we add, how we test it.
1. **Credentials**: leaked in repo, chat, logs; shared keys; no cap; no expiry.
2. **External systems (CRM etc.)**: rate limits, schema changes, duplicates written twice, write access too wide, customer data in logs.
3. **Security**: public URL = open wallet. Trigger token, rate limit, daily cap, pause switch, event text treated as data (prompt injection), no secrets in `/status` or errors.
4. **Memory and state**: free hosts restart and forget (duplicates return). Decide: accept for the lab, or move memory to a database (stretch goal).
5. **Performance**: cold start about a minute on free hosts, request timeouts, slow model calls, retries that multiply cost.
6. **Scale and cost**: what 50 or 500 events a night costs; what the caps do; what happens at the cap.
7. **Observability**: how the student will know it failed (Render logs, GitHub Actions status, Console usage).
8. **Public results**: who can read the GitHub Actions log, `/status` and the repo. In a public repo the nightly log is public. Acceptable for made-up lab data; never for real customer data.
Mark each Guarded / Accepted for now / Open. Be honest: Accepted and Open are allowed, hidden is not.

## Step 4: Build (in this order, small commits, student approves each)
**Two run modes only: mock data, or the Claude API key.** The hosted app has no Claude login. If the orchestration starts the `claude` command or has a login-based engine, leave that path out of the live version and route every model call through `ctx.model_call`. If an agent needs tools or long answers that `ctx.model_call` cannot give, stop and tell the student; do not bypass it, because the token cap lives there.
1. Put the orchestration's per-run logic into `service/desk.py` (`run_once`), keeping its contract and rules. Keep everything in server.py as is.
2. Run `python -m pytest -q service/tests`; add 2-3 tests for the student's own logic (duplicate event, hostile event text, empty input).
3. Run locally in mock mode: the student sets `RUN_TOKEN=local` in `service/.env` and leaves ANTHROPIC_API_KEY empty; then `python service/server.py` and call `/run`. Shadow mode stays ON.
4. Commit and push to GitHub (never `.env`). Confirm the `checks` workflow goes green.
5. Deploy: if the Render connector works, create the service from `render.yaml` and say exactly what you will create and wait for a yes; otherwise give the student the click path (Render > New > Blueprint > pick repo). Either way the student types RUN_TOKEN and ANTHROPIC_API_KEY into Render themselves, off the shared screen: in the form shown when the Blueprint is created, or later under service > Environment (README, "Where each secret goes").
6. Verify: `/healthz`, then `/run` with the token, then `/status`. Report the live URL.
7. Trigger: add repo secrets DESK_URL and RUN_TOKEN (student does it), then run the `nightly-run` workflow once by hand.
8. Stress: `python tools/stress.py <url> --n 50`. Expect some 429s. Explain the result in two sentences.
9. Memory lesson: open `/status`, note `remembered`; trigger a redeploy or wait for the idle spin-down; show it reset; link it to pain point 4.

## Step 5: Hand back
Update NEEDS.md and PAINPOINTS.md with what is true now. Print the four tabs the student should be able to open: Render service page, GitHub Actions run, Console usage page, the live URL. Never open the Render environment page or the Console keys page on a shared screen.

## Always
Shadow mode on until the student has reviewed enough samples. No real customer data in the lab. If a step fails twice, stop and say what you tried.
