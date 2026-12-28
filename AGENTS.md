# AGENTS.md — XBRL Agent v2

Operating contract for every coding agent in this repository.

**Taste:** before any building, writing, design, architecture, agent-prompt or analysis work, read `~/.agents/taste/README.md` and the file it names for that work. It holds the owner's principles; this project's own files win where they are more specific. If that folder is not on this machine, say so and continue with this project's files.

## Read first

An orchestrating session reads `docs/HANDOFF.md` before anything else.
Confirm its status against `git log` and `gh pr list`.

1. `docs/backend-plan.md`: the design, the build order and the decisions. Newer entries in the build log win.
2. `docs/requirements.md` section 3: the lessons from v1 that must hold.
3. `docs/api-contract.md`: what the browser and the server say to each other.
4. `docs/build-log.md`: what was built and why. The newest entry is at the end.
5. `docs/design.md`: how the browser app looks and behaves, and the approved prototypes behind it. Read it before any UI work.

Read v1 from `.v1-reference/`, a frozen copy at commit `4bb9c6bf` (not
committed here). v1 has moved on since: list its later changes with
`git -C /Users/user/Desktop/xbrl-agent log --oneline 4bb9c6bf..origin/main`.
Never change either copy.
`docs/v1-reuse-map.md` says what to copy and what it depends on.
`docs/agent-lessons.md` holds the lessons for the AI agents' instructions. When the
plan says "copy from v1", read the v1 file and its tests first, then copy the
smallest part that does the job, with its tests.

## Layout

- `app/`: the server (Python 3.12, FastAPI, PydanticAI, SQLite).
- `web/`: the browser app (React, TypeScript, Vite, plain CSS files).
- `tests/`: server tests (pytest). Browser tests sit beside the code (Vitest).
- `scripts/`: command-line tools. `docs/`: plans and decisions.
- `scripts/evaluate.py` and `scripts/evaluation/`: the evaluation kit, which scores the app on filings people have
  done. Read `docs/evaluation-guide.md` before using or changing it. Its Copilot skill is in `.github/skills/`.

## Rules

- **Python:** run everything with `venv/bin/python`. Never bare `python`.
- **Node:** if `node` is not found, run
  `export PATH="$(ls -d "$HOME"/.nvm/versions/node/*/bin | sort -V | tail -1):$PATH"` first.
- **Dependencies:** only what v1 already pins in its `constraints.txt`, at
  the same versions. Anything else needs the owner's approval: stop and say so.
- **Secrets:** keys and the gateway address live in `.env` only. Never in
  code, logs, tests or responses. Every other setting lives in the database
  and on the Settings page.
- **Files:** every file the app reads or writes goes through the safe-path
  helpers. Writes are atomic (temporary file, then swap).
- **Login:** every `/api/*` route needs a session, except login and health.
  Permissions are checked on the server.
- **Models:** only `app/models/factory.py` builds a model connection. No
  Gemini. GPT models use OpenAI's Responses interface.
- **Agents:** keep `end_strategy="early"`. An agent's own step limit fires
  before the library's request limit. Hard rules live in tools, and a tool
  that refuses says why in one plain sentence.
- **Figures and notes:** every write adds a history row. Heading rows refuse
  values. A total is never forced to balance. A missing line is not zero.
- **No feature switches for unfinished work.** No speculative options.
- **Keep it small.** A file over about 400 lines is a sign to split it.
- **Browser support:** Chrome and Edge only, version 151 or later (owner, 1 December 2026). Use their
  newest web features directly, with no fallbacks for other browsers and no polyfill packages. Before any
  browser work, read Google's Modern Web Guidance for the pattern
  (github.com/GoogleChrome/modern-web-guidance) and `docs/design.md`, "Behaviour".
- **Record everything, so any step can be debugged later** (owner, 18
  November 2026). Every model call goes in `model_calls` with tokens, cost,
  duration and any error, failed calls included. Every agent keeps its full
  transcript, and raw model output is kept even when it fails validation.
  Each meaningful step writes an event. The server log has a line per stage
  start and end and a full traceback for every failure. Everything is
  findable by run id and goes into the run's export. Document text, keys and
  passwords never go in the server log; document text lives only in the
  run's own records.

## Writing instructions for the AI agents inside the app

The agents do well when they can look, explore, check and fix. They do
badly when they are boxed in by rules written for last month's document.

- **Principles before rules.** An instruction says what good work looks
  like and why. It does not list label-by-label cases. A principle still
  works when a template or a report layout changes.
- **Give judgement room.** The agent decides how to read the document, in
  what order to work and which tool to use.
- **Tools and feedback over guardrails.** When an agent gets something
  wrong, first ask what it could not see or check. Give it a way to see it,
  or a tool result that tells it plainly what went wrong.
- **Fix the cause.** A failure on one document is fixed by a better general
  principle, tool or feedback. Add a validation rule or a document-specific
  instruction only when no general principle can cover it, and write down
  why beside it.
- **Carry v1's lessons as principles.** v1's statement instructions hold
  hard-won tips (signs, sub-schedules, which total owns a line, comparatives).
  Read all of them before writing v2's. Keep each lesson once, in the shared
  instructions, worded so it applies across statements.
- **Hard stops are few and live in code.** They are only for writes that
  would corrupt a filing, such as a value in a heading row. The nine for
  figures are in `docs/api-contract.md`, "Refusals". Each returns one
  plain sentence the agent can act on. Do not add to this list without the
  owner's agreement.

## Browser app

- `docs/design.md` is the design system (owner approved this version on
  5 December 2026). It sets the colours, the three font sizes, the four
  gaps, the two corner sizes, the alignment checks, interaction and motion,
  and the wording. Run `docs/alignment-check.js` on every screen you change.
- Colours, spacing and type come from `web/src/styles/tokens.css` only.
  The tokens and the shared parts hold the new look. Never type a value
  into a component or screen.
- One component per job: one button, one switch, one dropdown, one table,
  one status, one dialog. Reuse before adding.
- No helper text under fields, no small labels above titles, no small
  print under rows, no coloured edge lines, no dots, no pills. A status is
  a plain word with no fill: grey normally, orange when the user must
  act, red for a failure. No stat cards, no cards inside dialogs.
- Sentence case. Two weights: regular and semibold. Semibold is for titles
  only.

## Tests

- A test checks behaviour a user or another module depends on. No tests of
  private details.
- Live model calls are marked `live` and are left out of the default run.
- Run Playwright test suites only when the owner asks in the current task.

## Checking a filled mTool workbook

On the owner's Mac, `~/Desktop/mtool-check` shows and checks mTool workbooks without
Windows. Read its `README.md` and run its loop whenever a change affects a filled
workbook, template matching, notes or totals, or when you need to see what a
template or filled file looks like. Where that folder is absent, report the workbook
as not checked.

## Done

Work is done when it does what was asked (for a numbered build step, its
"done when" line in `docs/backend-plan.md` section 7) and:

- `venv/bin/python -m pytest tests/ -q` passes.
- `cd web && npm run build && npm test` passes, if `web/` changed.
- Nothing unrelated to the step changed.

A helper agent working from another agent's brief leaves commits, pushes and
pull requests to the orchestrator, which checks the work first. The main
agent may commit finished work to its branch, and asks the owner before it
opens a pull request.

## Reporting back

Plain business English, short sentences. Say what was built, every check
that ran with its result, every check that did not run and why, and anything
that only a Windows run can confirm.
