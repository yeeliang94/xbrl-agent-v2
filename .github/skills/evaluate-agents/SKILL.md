---
name: evaluate-agents
description: Measure how well the XBRL app files real reports, using the evaluation kit. Use when asked to add filings to the evaluation set, run or score an evaluation round, explain what went wrong in a round, or say whether a change made the app better.
---

# Evaluate the agents

The kit is one command, `scripts/evaluate.py`. It scores by fixed rules. You operate it and explain what it says.
You never decide a score.

On Windows, run it as `venv\Scripts\python.exe scripts\evaluate.py`. On a Mac, `venv/bin/python scripts/evaluate.py`.
Every command needs the data folder: `--data FOLDER`, unless `XBRL_EVAL_DIR` is set. If you do not know the folder, ask.

## What you may read

The data folder holds client documents. Read **only what the commands print**. That is case numbers, field names and
counts, and it is enough for every job here.

- Never open, list, search or copy a file in the data folder. That covers PDFs, workbooks, JSON, databases and logs.
- Never write a script that reads one.
- When a command says the details are in `errors.log`, ask the person to open it. Do not read it.
- If a job seems to need a file's content, stop and tell the person which file to open.
- Never commit, push or upload anything.

## Jobs

**Add filings.** The person puts each PDF and its filled workbook in `inbox`. Run `add`. Then ask them to open
`cases.xlsx`, check each pair and its list of notes, and answer the last column. Run `confirm`. Done when `list`
shows every new case as "ready", or you have told the person why one is not.

**Run a round.** A round costs money, so first say how many cases it will file and wait for a yes. Run
`run --label NAME`. Use a new label each time, such as the date and the change being tested. It takes minutes for each
filing, so wait for it to end. Done when it prints its summary. Report the figures table, the notes table and the number
that did not finish.

**Explain the misses.** Run `misses NAME`. Group them: which fields, which kind, which cases. Look for one cause behind
several misses, and find the code or instruction that could explain it. Say which misses you cannot explain. Write
causes in general words, such as "a table that continues on the next page loses its last rows". Done when every miss
is in a group or on the "cannot explain" list.

**Settle disagreements.** Run `settle NAME`. The person answers `settle.xlsx`. Do not suggest answers: they must
not know which answer is the app's. Then run `settled` and `score NAME`.

**Say whether a change helped.** Run `compare OLD NEW`. Give its verdict as printed: better, worse or cannot tell.
"Cannot tell" is a real answer, so do not argue it into a gain. A blocked change is not better.

## Rules

- Exam cases are totals only. Never run the exam group unless the person asks for it by name.
- Change no app code in the middle of a comparison. Both rounds must differ only by the change being tested.
- If a command refuses, give the person its sentence. Do not work around it. The refusals about the data folder and
  the company gateway protect client documents.

The measures are explained in `docs/evaluation-guide.md`.
