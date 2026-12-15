# Go-Live Kit (Meeting 10)

Goal by the end of the lab: your orchestration runs on **its own URL, outside Claude**, from **your GitHub repo**, and you can open **four tabs** that prove it: the Render service page, the GitHub Actions run, the Console usage page, and the live URL.

## What is in here
| Path | What it is |
|---|---|
| `.claude/skills/preflight` | "am I ready?" check: repo, secrets hygiene, tests, Claude connections |
| `.claude/skills/go-live` | the prompt target: say **make this orchestration operational** |
| `service/` | small web service: `/healthz`, `/status`, `/run` (token, rate limit, daily caps, pause) + tests |
| `service/desk.py` | the ONE file you change: your orchestration as `run_once` |
| `render.yaml` | Render Blueprint (free web service) |
| `.github/workflows` | `checks.yml` tests on every PR; `nightly.yml` free scheduler |
| `tools/stress.py` | 50-request stress test against your live URL |
| `templates/` | NEEDS, PAINPOINTS, SECRETS |

## Before class: your project is on GitHub
Render deploys from GitHub, so this must be done first. Do it BEFORE copying the kit in, so your own version is safe.
1. On github.com: **+** > **New repository**. Give it a name, choose Private or Public, and leave "Add a README", .gitignore and license OFF. Create it and copy its URL.
2. In your project folder, make sure a `.gitignore` file exists and contains the lines `.env` and `.mcp.json`.
3. In a terminal in your project folder (skip `git init` if it is already a git repo):
```
git init
git add -A
git status
```
**Stop and read the list.** If `.env` or any file with a key is in it, do not continue: run `git rm --cached <file>`, add it to `.gitignore`, and check again.
```
git commit -m "My orchestration before go-live"
git branch -M main
git remote add origin <your repo URL>
git push -u origin main
```
4. Done when: you refresh the repo page on github.com, see your files on `main`, and do NOT see `.env`.

If git says `origin` already exists, run `git remote -v`. If it points to the instructor's repo, change it to yours: `git remote set-url origin <your repo URL>`.

## Copying the kit in
The kit goes in the top folder of your repo (GitHub only runs workflows from there). **Do not overwrite your own files.** Your project may already have a `README.md`, a `.gitignore` or an `app` folder with its own `server.py`. Unzip the kit somewhere else and tell Claude:

> Copy the go-live kit from <folder> into this project. Do not overwrite any file of mine. Merge .gitignore, save the kit's README as GO-LIVE.md, and if I already have an app folder, put the kit's app in a folder called service and update render.yaml, the checks workflow and the two kit skills to match.

## The three words that matter
1. Open your project folder in Claude Code with the kit copied in, say: **/preflight**.
2. When it says READY, say: **make this orchestration operational**.
3. Claude asks questions, writes NEEDS.md and PAINPOINTS.md, you approve, then it builds. You click and paste secrets; Claude does the rest.

## Security rules (non-negotiable)
- Secret VALUES go only in your local `.env` and in the Render / GitHub dashboards, typed by you. Never in a chat with Claude, never in a screenshot, never on the shared screen.
- Use a NEW Claude API key for this app, in its own Console workspace, with a spend cap you can afford to lose. This is the only cap that always holds: the app's daily caps and its pause switch reset when the free host sleeps or restarts.
- **Check who can read your results.** In a public repo, the nightly run's log is public. That is fine for this lab's made-up data, so carry on. For any real system: private repo, or do not print results to logs.
- Your URL can spend your money. `RUN_TOKEN` + rate limit + daily caps + `SHADOW=1` are what stop a stranger. Keep them.

## Accounts (do before class, about 30 minutes)
1. **GitHub** (free). Private repos are free. Then do "Before class: your project is on GitHub" above.
2. **Render** (https://render.com): "Sign in with GitHub". Render sometimes asks for a card for a $1 verification that is reversed. This is your call. No card? Use the fallback below.
3. **Claude Console**: create a new workspace and key with a cap. API use is prepaid ($5 minimum) and separate from your Claude login. No key? Mock mode still works.
4. **n8n: do NOT sign up yet.** The 14-day trial starts at signup. Wait for the instructor.

## Two ways to run, and only two
| Mode | When | Cost |
|---|---|---|
| **Mock data** | `ANTHROPIC_API_KEY` is empty | free |
| **Live** | `ANTHROPIC_API_KEY` is set | your API credit |

Your lab may also have run on your laptop's Claude login (the `claude` command). That login does not exist on a host, so leave that path out of the live version. You still use Claude Code to build.

## Where each secret goes
Your laptop's `.env` never travels to GitHub or Render. You type each value once in every place that needs it, yourself, off the shared screen.

| Name | What it is | Type it in |
|---|---|---|
| `ANTHROPIC_API_KEY` | lets the app call Claude | Render |
| `RUN_TOKEN` | a long password you invent; whoever has it can run your app | Render **and** GitHub (and the n8n credential) |
| `DESK_URL` | your live address | GitHub |
| `LANGSMITH_API_KEY` and any other service key | only if your own code uses that service; the kit's app does not | Render |

**Render, first deploy:** New > Blueprint > pick your repo. Render asks for `RUN_TOKEN` and `ANTHROPIC_API_KEY` in the form.
**Render, later (add or change a key):** Dashboard > your service > **Environment** > under Environment Variables click **Edit** (if shown) > **Add variable** > Key and Value > **Save and deploy**. "Save only" does not update the running app.
**Many keys at once:** in the same place, the Add variable menu has **Import from .env**. Check the list before saving: `APP_ENV` should be `prod`, and `RUN_TOKEN` must not be `local`.
**GitHub:** your repo > **Settings** > **Secrets and variables** > **Actions** > **New repository secret**.
**Your laptop (local tests only):** `service/.env`.

Leaked a key, even for a second? Delete it where you created it, make a new one, and update the places above.

## What "free" really means on Render
- A free web service **goes to sleep after 15 idle minutes** and takes about a minute to wake.
- Its **disk is erased** on restart, redeploy and spin-down. Anything your orchestration "remembers" in a file or in memory is gone. You will watch this happen in the lab (`/status` > `remembered`). The fix is a database; that is the stretch goal.
- There is no free cron on Render. Your nightly trigger is a GitHub Actions schedule.
- In a **public** repo, GitHub switches a schedule off after 60 days without repository activity. Do not count on the nightly run itself as activity. Push a commit now and then, or re-enable it: Actions > nightly-run > **Enable workflow**.

## Connect GitHub to Claude (pick one)
- **Claude Desktop:** Settings > Connectors > GitHub. A code appears; approve it on github.com.
- **Claude Code:** the simplest is the `gh` CLI (`gh auth login`). For the MCP server with a personal access token: set it as `GITHUB_PAT` in your terminal (the command does not read `.env`), then, on Mac/Linux, `claude mcp add --transport http github https://api.githubcopilot.com/mcp/ --header "Authorization: Bearer $GITHUB_PAT"`. Check with `claude mcp list`.

## Connect Render to Claude (optional)
Claude Code: `/plugin install render@claude-plugins-official`, restart, and approve in the browser the first time. Render's server can create and deploy services and edit environment variables; it cannot delete services. If you prefer, skip it and click in the dashboard. You type secret values yourself either way.

**No-card fallback:** run the app on your laptop (see "Run the tests and the app locally") and show the live URL from the instructor's demo service. You still finish GitHub, tests, caps and the stress test locally.

## The n8n step (14-day trial, only when told)
1. Sign up at n8n for the free trial. Note the date; it ends in 14 days (about the middle of January, before the capstone on Jan 24).
2. New workflow: Schedule trigger (or Manual) > HTTP Request node: POST `<your URL>/run`, header `X-Run-Token` from an n8n credential (never typed into the node text), body `{}`. Run it once. Check `/status`.
3. Publish the workflow, then Settings > Instance-level MCP > **Enable MCP access**, open the workflow > **Available in MCP**.
4. Copy the Server URL (ends `/mcp-server/http`) and add it to Claude as a connector (OAuth). Run `/preflight` again: it must show n8n tools actually loading, not just "Connected".
5. Ask Claude: "list my n8n workflows and tell me when the last one ran".
All connected clients see every workflow you enable. Enable only this one.

## Run the tests and the app locally
From the project folder, in PowerShell:
```
python -m pip install -r service/requirements.txt pytest
python -m pytest -q service/tests
Copy-Item service/.env.example service/.env
```
Open `service/.env`, set `RUN_TOKEN=local`, leave `ANTHROPIC_API_KEY` empty, save. Then:
```
python service/server.py
```
In a second terminal:
```
curl.exe -s -X POST -H "X-Run-Token: local" http://localhost:8000/run
```
Mac/Linux: use `cp` instead of `Copy-Item` and `curl` instead of `curl.exe`.

It runs in **mock mode** (costs nothing) until `ANTHROPIC_API_KEY` is set. With a key in `service/.env`, local runs cost money too.

## Stretch goals
- Keep memory in a free database so duplicates stay suppressed across restarts (note: Render's free Postgres expires after 30 days; other free tiers exist).
- Move PRs to a "red check blocks merge" rule (needs a plan that supports branch protection on private repos, or a public repo).
- Raise autonomy from shadow to level 1 only after you have reviewed enough samples.
