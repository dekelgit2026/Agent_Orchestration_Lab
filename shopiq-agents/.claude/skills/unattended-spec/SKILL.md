---
name: unattended-spec
description: Update your feature spec for unattended operation. Finds or drafts spec.md, then interviews you and appends section 9 (trigger, authority per action, memory, stop rules, promotion gate). Run with /unattended-spec.
argument-hint: [--draft]
disable-model-invocation: true
---

# /unattended-spec: what changes in your spec when the agent can start without you?

In Lesson 4 you specified a feature. In Lesson 8 you built an agent. Today the person who used to press Run may be asleep. You do not build anything in this step.

## 1. Find or draft spec.md
- Look for `spec.md` in this folder (also `designs/*/spec.md`). If it exists, read it. Do not change sections 1 to 8, except the version line.
- If there is none, say so and draft one in the same eight sections from the files in this folder (README, CLAUDE.md, agent and skill files, sample data). Mark everything the files do not state as **ASSUMPTION**. The eight sections: 1 User and job, 2 Trigger and input, 3 AI task with "It will NOT...", 4 Output, 5 Human role, 6 Success metrics (baseline and target), 7 Failure modes, 8 Constraints. Show the draft and ask "What is wrong or missing?" once. Save it as `spec.md`.

## 2. Interview for section 9
Ask up to 7 questions, **one at a time**. Open each with what the spec already says, then ask only for what is missing:
1. What wakes it up (schedule or event), and what happens if that does not fire?
2. For every action it can take: what level (0 to 4) does it start at, and who can undo it, and how?
3. Which "It will NOT..." items become blocked actions? How will code or permissions enforce them, not only the prompt?
4. What must it remember between runs, and what kind is it: handled (exact lookup), learned, or knowledge?
5. When must it stop by itself (action cap, too many events, no input), and who owns the kill switch?
6. Who reads the digest, when, and what must they decide?
7. What numbers must shadow mode show before any action moves up one level, and what moves it back down? Write the gate now, before results exist.
If an answer is vague, push back once: ask for a number, a named role or a real example. If the user says "draft it", fill the rest and mark ASSUMPTION.

## 3. Write section 9
Use the structure of `templates/spec_section9_template.md`. Rules:
- Every action starts at level 1 (suggest). Level 4 (act silently) is not allowed. Money, deleting, contacting someone outside the company, and anything in "It will NOT..." are `blocked`.
- Propose a target level only when "who can undo it?" has a concrete answer.
- Tag each subsection [Brain], [Hands], [Loop] or [Start], as in the template.
- Do not invent facts. Mark unknowns "[to decide]".

## 4. Show, then save
Show section 9 and list the three decisions you were least sure about. Ask "Approved?". Only after a yes: append section 9 to `spec.md` and change the version line to v2 (unattended). If section 9 contradicts sections 1 to 8, say so and ask which wins.

## 5. Close
Say in one line which box is weakest. Next step: `/make-nights` (your own folder) or the night-desk skill (Renewal Radar). If this folder is a Git repo, commit with `git commit -m "spec: v2 unattended"`.
