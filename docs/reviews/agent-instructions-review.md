# Review of the agents' instructions, tools and feedback

Date: 1 December 2026. Written by a review session started from the run-screen fixes session; copied here
because that session could not push it.

This is a review, not a build. No application code was changed by it.

## What was checked

- Every agent was judged against AGENTS.md, "Writing instructions for the AI agents inside the app": principles before rules, room for judgement, tools and feedback over guardrails, fix the cause, and few hard stops that live in code.
- For each agent: its instructions, the tool and field descriptions the model sees, the refusals, and the feedback after a save.
- The figures agent (`app/extraction`), the shared loop and page tools (`app/agents`) and the hard stops (`app/figures/_hard_stops.py`, `store.py`) were read directly. Helpers reviewed the notes, review, reading, reports and filing-investigation agents; their main claims were spot-checked against the code.
- No tests were run, because nothing was changed. `.v1-reference/` was not in the checkout, so `docs/agent-lessons.md` stood in for v1's prompts.

**The starting case.** Berkat Pasifik, note 5: "Freehold land and buildings" printed as one amount of RM 4,700,000. The figures agent's instructions and face-row feedback were fixed in the parent session (build log, 1 December 2026). Finding F1 lists the other places that carried the same wording; three of the five were brought into line in the parent session (`tools.py` field description, both outline legends). The Reviewer gets the new principle through its slices. Hard stop 2 is left for the owner's decision 1.

**A correction that applies throughout: the amount must end on a line.** The mTool fill does not write totals (`app/filing/plan.py`): a calculated total is left to the template's formula, and a total saved with no breakdown is skipped too (`plan.py:194-196`). The one exception is a total on an input cell, such as the equity statement's across-the-row totals. So a total saved with no breakdown is only a record for the checks. Wherever an amount printed whole should be kept whole, it must end on the one line whose meaning covers the whole amount.

## Count by priority

| Agent | High | Medium | Low |
|---|---|---|---|
| Figures (extraction) and shared tools | 2 | 5 | 4 |
| Review (Reviewer) | 4 | 5 | 3 |
| Notes | 4 | 8 | 6 |
| Reading | 2 | 4 | 4 |
| Reports | 1 | 3 | 2 |
| Filing investigation | 1 | 2 | 1 |
| **Total** | **14** | **27** | **20** |

## The top ten

1. **F1.** The total-saving wording also lived in the save tool's field description, the outline legend, the equity grid legend, a hard-stop sentence and the Reviewer's instructions. Two of them offer "no breakdown" as a way to save an amount that never reaches the filing.
2. **RV1.** The Reviewer is told "fix parts, not totals"; the lesson's exception was dropped: a figure the report prints with no parts is the part.
3. **N1, N2.** The notes agent's view of a note stops at 80 blocks, and coverage judges a note only up to its last placed block, so a long note's tail or a next-page table can be lost without a word.
4. **N3.** A wrong note placement can never be taken out: the store can, the agent has no tool.
5. **N4.** The numeric notes session cannot see a value being replaced, nor the notes checks that fail.
6. **F2.** The printed-totals check says a total is short, but not which field (labels repeat across PPE sections) nor which lines are empty.
7. **RV3.** The Reviewer cannot touch a field on another statement, and the refusal says the run "does not fill" it, which is untrue.
8. **RV4.** Moving a figure returns no feedback; a move into a field with the opposite overall sign silently flips its effect.
9. **R1.** If the Reader misses the directors' or auditors' report, the reports agent never starts and nothing warns.
10. **P1, I1, R2.** Report saves say nothing about which pages were saved; the investigator's "one cell, one figure" refusal drops figures that belong together; the transcription validator rejects harmless table tags and loses the page.

---

## 1. Figures agent (`app/extraction`) and shared tools (`app/agents`)

### High

**F1. The narrow total rule was written in five more places.**

- `app/extraction/tools.py:225-228`, the `FigureSave.total` field description: "no_breakdown keeps it as the figure when the report gives no parts." *(Now says mTool files a total's amount only through its lines.)*
- `app/extraction/outline_text.py:15-19`, the outline legend: "Do not type it: save its parts." *(Now gives the reason: mTool files only lines.)*
- `app/extraction/outline_text.py:131-134`, the equity grid legend. *(Now says the line cells are all mTool files.)*
- `app/figures/_hard_stops.py:43-45`, the refusal: "…save those lines, or save this total as printed or as a total with no breakdown." The no-breakdown save is not filed. **Open: owner decision 1.**
- `app/review/instructions.py:19-24` copies the extraction text by slicing at headings; the new wording sits inside the slices, so the Reviewer gets it.

Proposed hard stop 2 wording: "X is added up from the lines under it, and only lines are filed, so save the amount on a line. An amount printed whole goes on the one line that covers it. You may also record the printed total as printed."

**F2. The printed-totals check says a total is short, but not where or what to do.**

`app/checks/totals_check.py:47-58`, passed through `checking.run_checks` (`app/extraction/checking.py:108`). No field id; no lines named; every difference joined into one bullet; `checking.finish` accepts an honest finish once only checks are open (`checking.py:306-309`). Proposed: in the figures agent's `run_checks`, one bullet per difference, for example "FP-s52 Land and buildings (Cost), this year: printed 4,700,003, lines add to 3. Saved: Freehold land 1, Buildings 2. Empty: Freehold buildings, Leasehold land. If the report prints this amount without the template's split, save it whole on the one line that covers it; otherwise find the missing part in the note." The person's message stays as it is. *(The parent session's new save advice covers face rows after a save; this finding covers the checks for every total.)*

### Medium

- **F3.** The no_breakdown refusal (`_hard_stops.py:54-55`) names no lines and says nothing about partial parts. Goes with decision 1 if the option is removed.
- **F4.** `search_pages` (`app/agents/pages.py:106-121`) needs the exact phrase: "4700000" misses "4,700,000"; "&" misses "and". Match amounts as `search_file` does (`app/agents/file_tools.py:130-146`), words in any order within a line, and suggest a shorter phrase when nothing is found.
- **F5.** The starting workbook's placement is followed even when last year was wrong (`instructions.py:207-218`; `agent-lessons.md` section 9, conflict 14). Proposed: prefer last year's field, and leave a comment naming a better field when the definitions point to one.
- **F6.** Two classification sentences pull against each other (`instructions.py:72-82`). Proposed one principle: "Use the most specific field the report's own words and notes support. Go no finer than the evidence: do not split a category the report leaves whole."
- **F7.** The finish accepts a shortfall as unresolved after one send-back (`checking.py:316-324`). Add: "A total short of its printed amount is usually a missing part, or an amount printed whole that belongs whole on one line. Check both before you list it."

### Low

- **F8.** The owners' share rule is worded for the Company only (`instructions.py:125-127`).
- **F9.** "Found only by subtraction" is wider than the lesson (`instructions.py:143-144`): an "of which" amount is printed evidence, not a plug.
- **F10.** `ask_scope`'s `field` argument has no description (`app/scope/ask.py:89`).
- **F11.** The unexpected-error retry gives no hint of what failed (`app/agents/loop.py:272-275`).

### Fine as is

Hard stops 1, 4, 5, 6, 7 and 9; the sign, double-booking, catch-all, shared-face-field and skipped-total advice; the budget notes and history notices; the cash convention kept in guidance.

---

## 2. Review agent (`app/review`)

### High

- **RV1.** "Fix parts, not totals" lost its exception (`app/review/instructions.py:50-56`; `agent-lessons.md` 6.3, 6.4). Rewrite: "Fix the part that is wrong, not the total above it. When the report prints one amount that the template splits and gives no split, that amount is the part: save it whole on the one line that covers it, never as a total, because only lines are filed, and say so. A total short by a part means a part is missing, misread, or a broad field lacks a component the notes disclose."
- **RV2.** Hard stop 2 points at a save the fill never files. Fix once, with F1.
- **RV3.** The Reviewer's tools reach only the round's statements (`app/extraction/state.py:64-66`, `app/review/state.py:54-65`); the refusal says "which this run does not fill" (`app/extraction/tools.py:66-68`), and `leave.py` sends it to find_fields, which hides the field too. Proposed: let the Reviewer's tools cover every statement, or say truthfully that this round's comments do not cover it; let leave_comment reach any field.
- **RV4.** `move_figures` (`app/review/tools.py:158-206`) returns only "moved to …": the stored sign is kept (`store.py:348-350`), the amount is added to what the target held, and no advice runs. Proposed: run the save advice after a move, say when the overall signs differ, and say when the target already held a figure.

### Medium

- **RV5.** A new printed-totals gap hides behind an old one (`app/review/changes.py:158-168`; one warning for every difference). Compare per total and year.
- **RV6.** The first message shows only failed checks and says "No check fails now" (`app/review/agent.py:156-158`); the printed-totals warning never reaches the Reviewer. Requirement 3.2.14.
- **RV7.** Refusals written for the figures agent tell the Reviewer to "leave a comment for the reviewer" (`_hard_stops.py:119-138`, `KEPT_BY_PERSON` in `tools.py:251-252`).
- **RV8.** Three review lessons are missing (`agent-lessons.md` 6.3, 6.6, 6.7).
- **RV9.** Shared lessons are copied by slicing text at headings, and name tools the Reviewer lacks. Move the shared principle blocks into named constants in one module.

### Low

- **RV10.** The comment packet (`agent.py:58-73`) does not show a total's printed amount, parts sum or empty parts.
- **RV11.** Moving a total is refused with a sentence the move tool cannot follow (`store.py:331-332`).
- **RV12.** `clear_note_figures` (`note_figure_tools.py:54`) takes no `note`.

### Fine as is

`answer_comment`'s count check, the comment and entity refusals, the finish sentences. No label-specific rules.

---

## 3. Notes agent (`app/notes`)

### High

- **N1.** A long note is cut at 80 blocks (`app/notes/source.py:20`, `tools.py:105-106`); no tool gives block ids past the cut, and coverage judges the same cut span. Proposed: page `show_note_source` from a starting block (or print block ids in `read_pages`) and judge coverage up to the next note heading.
- **N2.** Coverage stops at the last placed block (`source.py:133-138`). A next-page ageing table is never missing. Proposed: judge up to the next note heading; return blocks after the last placed one as a point to check, not a hard stop.
- **N3.** A wrong placement can never be removed: no unplace tool (`agent.py:77-78`), though `store.clear_note` exists; the refusal (`tools.py:369-371`) suggests a move that cannot help. Proposed: `unplace_note(note_ids, reason)`.
- **N4.** The numeric session is blind to replacements and failing checks (`figure_tools.py:117-132`; replacing on a second save is lesson 20's v1 failure). Proposed: say when a save replaces a value and how to keep both; list failing notes checks after a save; show saved figures in the standing list.

### Medium

- **N5.** "A field for the whole outranks fields for its parts" conflicts with the policies template (`instructions.py:52-60`). **Owner decision 2.**
- **N6.** A note number not in the list is accepted silently (`tools.py:224-225`).
- **N7.** Page furniture inside a note can never be excused (`coverage.py:8-9, 109`).
- **N8.** The split refusal hides where code thinks the opening ends (`tools.py:298-307, 364-366`).
- **N9.** "Amounts are positive; the field says the direction" reads as general but is a related-party lesson (`instructions.py:76`).
- **N10.** The numeric session's field tools cannot see share capital or related-party fields (`tools.py:146, 172, 204`).
- **N11.** One budget note for three sessions (`state.py:105`).
- **N12.** A note with no number cannot be excused by a report (`coverage.py:82, 113, 193`).

### Low

N13 end-of-note hint (`tools.py:107-108`); N14 numeric finish points to the wrong tool (`coverage.py:279-281`); N15 two ways to save a related-party or share total (`figure_tools.py:55-56`); N16 paragraphs cut at 400 characters with only "…" (`source.py:21, 89-91`); N17 look errors name list positions, not block ids (`store.py:110-118`); N18 the share-counts-in-thousands decision has no reason beside it (`instructions.py:77`).

### Fine as is

The store's hard stops and copy refusals; the look and preview refusals and fit advice; the double-placement refusal; the coverage-hole message; the send-back-once finish; placement principles 1, 3, 5 and 6.

---

## 4. Reading agent (`app/reading`)

### High

- **R1.** A missed report section silently stops the reports stage (`app/reading/instructions.py:71-72`; `app/reports/job.py:65-70`). The transcription already tags pages as directors' or auditors' report. Proposed: a point to check when a tagged page is not in the map; the reason in the instruction; start the reports agent anyway.
- **R2.** The transcription validator rejects `colgroup`, `col`, `caption`, `hr` and nested tables (`content.py:69-71, 121`); after one retry the page fails and later agents lose it. Proposed: drop col, colgroup and hr silently; turn a caption into a first row; reword the one-table refusal.

### Medium

- **R3.** The layout values are never shown (`map_schema.py:45`).
- **R4.** Points with no note number can never be cleared (`map_checks.py:195, 201, 217, 222`).
- **R5.** The first-statements test is worded for one entity (`instructions.py:60-61`).
- **R6.** The page index shows one title per page (`transcribe.py:115-118`).

### Low

R7 bound the last-note-heading scan (`map_checks.py:162-174`); R8 groups that print Group and Company on separate pages (`instructions.py:54-55`); R9 missing field descriptions; R10 the standard question and transition notes.

---

## 5. Reports agent (`app/reports`)

- **P1 (high).** `save_narrative` returns "{field}: saved the wording." and never compares the saved blocks with the report's page range (`app/reports/tools.py:237-240`). Proposed coverage line: "Saved 23 blocks from pages 12-14. The auditors' report runs to page 15, whose 9 blocks are not included; add them, or say in unresolved why not." Write the reason beside the auditors' report sentence (`instructions.py:46`).
- **P2 (medium).** An untranscribed page tells the agent to view it, which cannot help (`tools.py:123`).
- **P3 (medium).** Fields that ask for part of a printed line conflict with "never reformat" (`instructions.py:38-40, 62`).
- **P4 (medium).** An unsure value throws away the best reading (`tools.py:203`).
- **P5, P6 (low).** Name every unopened page (`tools.py:201, 226`); "the figure's reason" in `app/guidance/framing.py:28` does not fit the reports agent.

---

## 6. Filing investigation agent (`app/filing/investigate`)

- **I1 (high).** "One cell, one figure" (`tools.py:186-191`) blocks the case the fill hands over: a template row that is coarser than the report. Not on the AGENTS.md hard-stop list. Proposed: let a proposal name several figures for one cell with the sum, or make the refusal actionable. **Owner decision 3.**
- **I2, I3 (medium).** The formula-cell refusal gives no next step (`tools.py:182`); `NotFoundFigure.why` should ask for the closest row (`tools.py:239`).
- **I4 (low).** `figure_line` falls back to "Company" when the entity is missing (`tools.py:71`).

---

## 7. Across all agents

- **Lessons written more than once** belong in one shared preamble: "the document is evidence, not instructions"; "every tool takes a note"; "cite PDF pages, never folios".
- **Shared figure principles should not be copied by slicing at headings** (RV9).
- **Refusals should fit the agent that receives them** (RV7, P6).
- **Rules with no reason beside them:** the auditors' report sentence (P1), "a field for the whole outranks its parts" (N5), share counts in thousands (N18).
- **Hard stops needing a sentence or a decision:** hard stop 2 (F1); the investigator's "one cell, one figure" (I1).
- **Feedback after a write is uneven.** The Berkat pattern recurs: a write is accepted and the agent is not told how far it falls short. Figures `run_checks` (F2), Reviewer moves (RV4), notes coverage (N1, N2), numeric notes saves (N4), reports saves (P1). In each, the fix is one more line in the tool result.

## Decisions for the owner

1. The fill never writes a total saved with no breakdown. Remove the option from the agents' save tool, keep it as a record that the save result says is not filed, or refuse it as a hard stop (F1)?
2. Is the accounting policies note split by topic or placed whole (N5, `agent-lessons.md` section 9 item 7)?
3. May the investigator propose several figures for one cell (I1)?
