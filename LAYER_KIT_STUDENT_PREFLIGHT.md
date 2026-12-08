# Layer kit: pre-flight and weekend guide (Meeting 9, Track A)

**Goal:** your Meeting 8 orchestration learns to wake up on its own. It re-checks something on a schedule, decides, and
*proposes* what to do. You keep working in **your own Meeting 8 folder**; the kit only adds files to it.

| When | What |
| --- | --- |
| Thursday | You get the kit (`layer_kit_v1.zip`) and this guide |
| Weekend | Part 1 (pre-flight), Part 2 (add the kit), Part 3 (kit steps 1-3), Part 4 (your Autopilot tab) |
| In class | Kit steps 4-6: the real scheduled task, breaking it on purpose, the promotion decision |

Rules for everyone (from the kit README):
- **Shadow mode only.** The agent proposes; it never sends, books, buys or posts. A "sent" message is a file.
- Level 4 (act without a human) is not allowed.
- No keys, passwords or real customer data in the chat or in the folder. An API key lives only in `.env`, which you never share or commit.
- If your Meeting 8 system does not run, tell the instructor before class. Switching to the Renewal Radar kit is a normal choice, not a failure.

---

## Part 1. Pre-flight checks (15 minutes, $0)

Do these before you add anything. Each one has a check you can see.

| # | Check | How | You should see |
| --- | --- | --- | --- |
| 1 | Your Meeting 8 system still runs | Run it once, the usual way (console or CLI) | One finished run with a result |
| 2 | Python works | `python --version` | 3.11 or newer |
| 3 | Claude Code CLI is installed and logged in | `claude --version`, then `claude auth status` | A version and your account. Using an API key instead? Put it in `.env` only. |
| 4 | A save point before the kit | In Claude, in your Meeting 8 folder: *"Make a backup zip of this folder next to it, named with today's date."* (If you already know git: `git init` and one commit. No GitHub account needed.) | A zip, or a commit you can go back to |
| 5 | Your folder has a spec | Open `spec.md` (or your Meeting 8 brief) | Sections 1-8 from Meeting 8. The kit adds section 9. |

```powershell
python --version
```
```powershell
claude auth status
```

---

## Part 2. Add the kit to your folder (5 minutes, $0)

1. Unzip the kit. Copy the three folders inside `skills/` into `.claude/skills/` in your Meeting 8 folder (create `.claude/skills/` if it does not exist).
2. Copy `templates/` into your Meeting 8 folder.
3. In Claude, open your Meeting 8 folder and ask: *"Create the folders inbox, state, control, nights and output (with drafts inside it) if they do not exist."* Nothing else.
4. Type `/` and check that you see `unattended-spec`, `make-nights` and `wake-routine`.

---

## Part 3. The starting prompt and kit steps 1-3 (weekend, about 1-2 hours, under $1)

### 3.1 The starting prompt (plan first, no code yet)

This is the prompt the instructor used to start ShopIQ 2.0:

> let's create a new branch. and in that new branch I want to work on shopIQ 2.0 - with an autonomous agent that will
> start a search per scheduler based on past queries. (the purpose of this autonomous agent, in a very seasonal way -
> there are deals and sales the user isn't always aware of; by running every once in a while on its own, reaching a
> defined conclusion and supplying a recommendation, the shopper can get better insight on things he even forgot he
> looked for in the first place.) attached is the relevant kit I've made for this experiment, let's start the planning.

It worked, but Claude had to ask or guess several things. **Use this refined version instead.** Fill in the
`< >` parts for your own system:

```text
I am adding the layer kit (in .claude/skills/ and templates/) to my Meeting 8 system: <one line: what my system does>.
Goal: an unattended agent that wakes on a schedule, re-checks <what: past searches / open items / my data source>,
and tells the user only when something really changed (<what counts as a change: e.g. price drop >= 5 %,
a new option that fits, an item that needs a human>).

Constraints:
- Shadow mode: every action is a proposal (level 1). Never send, buy, book or post. Level 4 is not allowed.
- The existing system is not rewritten. The agent calls it through one entry point (a script or command I can run).
- Code computes every number and every rule (dates, prices, thresholds, duplicates). The model only judges and writes.
- Cost cap per wake: <$0.50>. Max <3> full runs of my system per wake.
- Memory in state/ (JSON files). Input arrives as a CSV in inbox/. Kill switch: control/PAUSE.

Do not write code yet. First give me a plan: the trigger, the input, the memory files, the decision rules,
the action table with levels, the stop rules, and which files are new or changed. Then we go through the kit
steps 1-6 one at a time, each ending with its gate.
```

Why the changes: the original left out *what counts as a deal*, the cost cap, the authority level and "plan before
code". Each of those cost a round of questions or a fix later in the instructor's build. Naming them up front is
the cheapest fix there is.

### 3.2 Kit steps 1-3

`unattended-spec` and `make-nights` can only start when **you** type them (Claude will not start them by itself).

| Step | You type | Gate (done when) | Tip from the instructor's build |
| --- | --- | --- | --- |
| 1 | `/unattended-spec` | Section 9 in `spec.md`, approved by you | Write the deal/change thresholds as numbers. "A good deal" is not a rule. |
| 2 | `/make-nights <your sample data>` | `nights/` 1 to 4 and `autonomy_cases.csv` | Expected behaviour is written **before** any run, from the spec, not from what the model does. |
| 3 | Copy night 1 to `inbox/`, then `/wake-routine` | A digest, proposals, state files, **zero real actions** | Read the digest yourself. Any number in it should come from a script, not from the model. |

Before step 3, ask Claude to make the wake **cheap and safe to run unattended**. Use this prompt:

```text
Make the wake runnable unattended from the command line, like this:
claude -p "/wake-routine" --output-format stream-json --verbose --model sonnet --max-budget-usd 0.50
  --permission-mode dontAsk --allowedTools "<only what the wake needs: Read, Glob, Grep, Write(output/**),
  Bash(python tools/<my script>.py:*) ...>" --disallowedTools "WebFetch,WebSearch"
  --setting-sources project --no-session-persistence --strict-mcp-config --mcp-config "{\"mcpServers\":{}}"
  --max-turns 80
Add to CLAUDE.md: run each script as its own Bash command (no cd, &&, pipes); take the run id and time from a
script (you cannot read the clock); write only in output/ and state/.
Then wrap it in start_wake.ps1 that logs to output/wake_<time>.log in UTF-8.
```

---

## Part 4. Your own Autopilot tab: observability and a testing area (weekend, about 1 hour, $0 to build)

This gives you a screen where you **see** every wake: what ran, what it cost, what it proposed. It also has a
countdown you can arm, so you watch a scheduled run happen "as if you were not there".

### 4.1 The prompts the instructor used

The tab came from three short prompts, sent at different times:

> is there a way to put a dedicated tab in the localhost UI that will serve as both A) a dashboard for the night
> runs (what was run and the overall results) and B) a dedicated scheduler simulator, where I can put a counter
> (like 3 minutes) that shows what will happen when the run time arrives, and then observe the run in real time?
> (as if I'm not there)

> the students have their own Claude account and CLI, and an API key setup as well (to each their own)

> if I run the Autopilot will I "ruin" anything from the results currently in the system? + can we add a mock run
> in the Autopilot (so students will see how the schedule is working)

### 4.2 The refined prompt: one message instead of three

Sending everything at once means no rework. The safety parts (mock by default, snapshot before reset) were added
late in the original build. Here they are built in from the start:

```text
Add an "Autopilot" tab to my localhost console (if I have no console, make one small page served by a Python
script on a free port). It must not change how my normal runs work.

A) Dashboard, read from the files the wakes leave (never from the model's memory):
   - a table of wakes: time, input file, events in, duplicates, quarantined, proposed, escalated, stop reason, cost
   - alerts (output/alerts.md), proposals (output/proposed_actions.csv), the latest digest
   - autonomy cases with pass/fail, scored by a script
   - total cost spent so far

B) Scheduler simulator:
   - pick a night (1-5), set a countdown (default 3 minutes), press Arm; show what will happen when it fires
     (expected behaviour for that night, from nights/)
   - when it fires, stream each step live: every tool call, result and the running cost
   - a Kill switch toggle (creates/removes control/PAUSE) and Cancel
   - auth choice: Mock ($0, the default), my Claude login, or my API key from .env

Mock mode: a script plays the agent's steps on the REAL rule scripts, in a temporary sandbox copy of state/.
It costs $0 and writes nothing to state/, output/ or inbox/.

Safety: a "Reset demo state" button that first saves a snapshot to snapshots/<time>-<label>/ (gitignored),
plus a restore option. A real wake uses the same command as start_wake.ps1, so the tab and the scheduled task
behave the same.

Plan first, then build, then show me the tab running a Mock night 2 end to end.
```

### 4.3 Check it works ($0)

1. Open the Autopilot tab. Choose **Mock ($0)**, night 1, countdown 0:30, Arm.
2. Watch the countdown, then the steps streaming in. When it finishes, the dashboard shows the result.
3. Run Mock on night 2. Duplicates from night 1 should be skipped.
4. Turn on the Kill switch and run Mock on night 3. It should stop at once with a PAUSED alert.
5. Optional, about $0.10-0.25: run **one** real night 1 on your login. Compare it with the Mock. Do they agree?

---

## Pitfalls we hit, so you don't have to

| What happened | Why | Fix |
| --- | --- | --- |
| The first wake hit its cost cap after 3 turns | All my connectors (74 tools) were loaded into the wake | `--strict-mcp-config --mcp-config "{\"mcpServers\":{}}"` |
| A command was denied | The allow-list blocks chained commands (`cd x && ...`) | One script per Bash command (in CLAUDE.md) |
| Wrong times in the log | The model cannot read the clock, so it invented one | A script prints `now` and `run_id`; the model copies them |
| The same proposal every night | Nothing remembered that it was already proposed | A state file for "already proposed" |
| The scheduled task never ran | The laptop was on battery | Task settings: allow start on battery; start when available |
| The log was unreadable | PowerShell wrote UTF-16 | `Add-Content -Encoding UTF8` |
| A search ran out of money before the recommendation | The run's cost cap is checked after each step, not before | Keep a reserve for the last step, or raise the cap for live runs |

Cost to expect: a real wake costs about $0.10-0.25 on your login, and a live search inside it $0.20-0.35. Mock is $0.

---

## Bring to class (done = all checked)

- [ ] Pre-flight 1-5 done; backup made
- [ ] `/` shows the 3 kit skills
- [ ] Section 9 approved in `spec.md`
- [ ] `nights/` 1-4 and `autonomy_cases.csv`
- [ ] One shadow wake on night 1: digest + proposals, zero real actions
- [ ] Autopilot tab: Mock nights 1, 2 and 3 (kill switch) run
- [ ] One question you could not solve
