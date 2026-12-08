# Lesson 9 pre-flight: the layer kit and your Autopilot tab

This weekend you make **your own orchestration** wake up on its own, and you add a screen to watch it happen.
You need three things: your orchestration with its localhost GUI, Claude Code logged in (`claude auth status`),
and the kit (`layer_kit_v1.zip`). You don't rebuild anything: the kit only adds files.

Rules: shadow mode only (the agent proposes, it never sends, buys, books or posts); no keys, passwords or real
customer data in the chat or the folder. Before you start, make a backup copy of your folder.

---

## 1. Add the kit (5 minutes)

1. Unzip the kit. Copy the three folders inside `skills/` into `.claude/skills/` in your folder.
2. Copy `templates/` into your folder.
3. In Claude, open your folder and ask: *"Create the folders inbox, state, control, nights and output (with drafts inside it) if they do not exist."*
4. Type `/` and check that you see `unattended-spec`, `make-nights` and `wake-routine`.

## 2. The kickoff prompt

Fill in the `< >` parts and send it in your folder. It asks for a plan first, no code yet.

```text
I am adding the layer kit (in .claude/skills/ and templates/) to my orchestration: <one line: what it does>.
Goal: an unattended agent that wakes on a schedule, re-checks <what: past searches / open items / my data>,
and tells the user only when something really changed (<what counts as a change, in numbers:
e.g. price drop >= 5 %, a new option that fits, an item that needs a human>).

Constraints:
- Shadow mode: every action is a proposal (level 1). Never send, buy, book or post. Level 4 is not allowed.
- My existing system is not rewritten. The agent calls it through one entry point (a script or command).
- Code computes every number and rule (dates, prices, thresholds, duplicates). The model only judges and writes.
- Cost cap per wake: $0.50. Max 3 full runs of my system per wake.
- Memory in state/ (JSON). Input arrives as a CSV in inbox/. Kill switch: control/PAUSE.
- The wake runs with no connectors and an allow-list: claude -p "/wake-routine" --permission-mode dontAsk
  --strict-mcp-config --mcp-config "{\"mcpServers\":{}}" --max-budget-usd 0.50 --disallowedTools "WebFetch,WebSearch"

Do not write code yet. First give me a plan: trigger, input, memory files, decision rules, the action table
with levels, stop rules, and which files are new or changed. Then we go through the kit steps one at a time,
each ending with its gate.
```

## 3. Kit steps 1-3

| Step | You type | Done when |
| --- | --- | --- |
| 1 | `/unattended-spec` | Section 9 in `spec.md`, approved by you |
| 2 | `/make-nights <your sample data>` | `nights/` 1 to 4 and `autonomy_cases.csv` |
| 3 | Copy night 1 to `inbox/`, then `/wake-routine` | A digest, proposals and state files; zero real actions |

`/unattended-spec` and `/make-nights` only start when you type them.

## 4. The Autopilot tab on your GUI

Send this in your folder once step 3 works:

```text
Add an "Autopilot" tab to my existing localhost GUI. It must not change how my normal runs work.

A) Dashboard, read from the files the wakes leave (never from the model's memory): a table of wakes (time,
   input file, events in, duplicates, quarantined, proposed, escalated, stop reason, cost), the alerts,
   the proposals, the latest digest, the autonomy cases with pass/fail, and the total cost so far.

B) Scheduler simulator: pick a night (1-5), set a countdown (default 3 minutes) and press Arm. Show what
   should happen for that night (from nights/). When the countdown ends, stream each step live: every tool
   call, its result and the running cost. Add a Kill switch toggle (creates/removes control/PAUSE) and Cancel.
   Auth choice: Mock ($0, the default), my Claude login, or my API key from .env.

Mock mode: a script plays the agent's steps on the real rule scripts, in a temporary copy of state/.
It costs $0 and writes nothing to state/, output/ or inbox/.

Safety: a "Reset demo state" button that first saves a snapshot to snapshots/<time>/, plus a restore option.
A real wake uses the same command as the scheduled task, so both behave the same.

Plan first, then build, then show me the tab running a Mock night 2 end to end.
```

## 5. Test it ($0)

1. Autopilot tab → **Mock**, night 1, countdown 0:30, **Arm**. Watch the countdown, then the steps stream in.
2. Mock night 2: duplicates from night 1 are skipped.
3. Kill switch on, Mock night 3: it stops at once with a PAUSED alert.
4. Optional (about $0.10-0.25): one real night 1 on your login. Does it agree with the Mock?

**Bring to class:** section 9 approved, nights 1-4, one shadow wake on night 1, and the Autopilot tab running
Mock nights 1-3. Plus one question you could not solve.
