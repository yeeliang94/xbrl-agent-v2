# Evaluation plan

28 December 2026. Agreed by the owner. Steps 1, 2, 3 and 5 of section 10 are built and tested on the Mac; the pilot at
work is next. How to use the kit is in `docs/evaluation-guide.md`. Section 11 says what the Codex review of this plan
changed, and section 12 what the reviews of the finished kit changed.

## 1. The decision

**Extend the benchmark runner already in `scripts/benchmark.py`. Keep it outside the app. Let GitHub Copilot
operate it through a skill, while fixed rules do the scoring.**

| Question | Answer |
|---|---|
| A module in the app? | No. v1 had one, and it was retired. Only the owner needs it, and `scripts/` never ships to Azure |
| Who gives the score? | Code. The same run always gets the same score |
| What does Copilot do? | Adds filings, starts a round, explains misses. It never decides a score |
| Where does client data live? | One restricted folder on the enterprise machine, outside the repository |
| Who settles disagreements? | A person, once. The answer is kept for every later round |

The runner already starts a private copy of the app with its own database, uploads each PDF, confirms setup,
answers the agents' questions, repeats runs, and saves time, cost and scores. No browser is needed.

**Why the enterprise data matters now.** Of 60 saved runs on Doc 1 to 3, 32 were perfect on figures and the
lowest was 91%. These documents have almost no room left to show an improvement.

## 2. Fix the ruler first

Tested on 28 December 2026 with the made-up demo run, scoring against a filled workbook:

| What went wrong in the run | "Complete and accurate" |
|---|---|
| Nothing | 100% |
| The whole cash flow statement was missed | 100% |
| The balance sheet was put in the wrong layout | 100% |
| 30 invented figures were added | 100% (30 "extra" shown beside it) |

For notes, only the field is compared. A note in the right field scores as right even if its text is missing.

Cause: the workbook is read only through the templates the run chose. It must be read in full first, whatever
the run chose, so that a missed statement counts as zero.

Other gaps in the runner: it took a hand-made answer key and not a filled workbook, it did not score notes,
it started Python by a Mac path so it could not start on Windows, and its results sat inside the repository folder.

The kit (`scripts/evaluate.py`) closes these. The app's own comparison screen still has the gaps in the table.

## 3. The data set

One folder per filing, named by number only:

```
case-017/
  source.pdf      the final report
  filled.xlsx     the workbook the person filled
  case.json       facts, tags and the list of notes
  settled.json    disagreements a person has settled
```

Last year's workbook, which a team would sometimes have had, is not used yet.

**Building a filing is automatic.** The owner drops a PDF and its filled workbook into one inbox folder and runs one
command. The kit reads the workbook and builds the case:

| Read from the workbook | How |
|---|---|
| Standard, Company or Group, unit, year end, first-year company | The filing information sheet |
| Layout of each statement | Which statement sheets the workbook has. mTool only includes the layouts chosen for that filing |
| Every figure, this year and last year | Each cell's official SSM name, not its position |
| Every filled note, with its field and full text | mTool's hidden note store |
| Accounting policies whole or by topic | Which policy fields are filled |

Then it runs the two checks below, tags the filing and lists only what needs a person. A folder of many pairs goes
through in one go. A file it cannot read or pair is listed with the reason, never guessed.

Tested on 28 December 2026: the standard, level, unit, layouts and first-year company came out right for all ten
genuine mTool templates in `templates/`. Not tested: a workbook a person filled, the
order-of-liquidity layout (no sample), and older mTool versions.

**The workbook is evidence, not the truth.** People leave notes out, shorten them, paste tables as pictures and
make mistakes. So adding a filing has two checks:

- **Is it a true pair?** The kit looks for the workbook's largest amounts, its company and its year end in the PDF,
  and says what it did not find. The level and the unit are shown for the person to check. The PDF is the
  final version, not a draft.
- **What should be there?** The kit lists every note it finds in the PDF, with pages. Sub-sections and tables need no
  list of their own, because every printed line of a note is checked. A person corrects and confirms the list before any run. Completeness is measured against this list, so a note
  that both the app and the workbook missed still counts as missed.

**Which filings.** Cover the kinds that differ: MFRS and MPERS, Company and Group, digital and scanned, short and
long, each layout, RM and RM'000, first-year companies. Include difficult ones, and record what was left out and
why, so the set is not only the tidy filings.

**How many.** Ten for the pilot, then about 40, in two groups split by company:

- **Practice (about 25).** Misses are read and fixed.
- **Exam (about 15).** Only totals are read. Once its misses are read, a filing moves to practice and a new
  company replaces it.

## 4. Scoring figures

| Measure | Meaning |
|---|---|
| **Recovered** | Of all the cells that should be filled, the share the app got right. A missed statement is zero |
| **Correct as submitted** | Of all the cells the app filled, the share that are right. Invented figures lower it |
| **Wrong and not flagged** | Wrong figures the app did not put in "For review". This is the number that matters most, because a person may never look at them |

Misses are listed by kind: missing, wrong amount, sign, scale, wrong field, wrong year. Cells that could not be
read are always shown. Results are by statement and by filing, so one long report does not dominate.

## 5. Scoring notes

Six questions, each answered on its own. A note is **ready without editing** only when every one passes.

| Question | How it is checked |
|---|---|
| 1. Was it found? | Against the confirmed list from the PDF |
| 2. Is it in the right field? | Against the workbook and settled answers. Allowed splits, merges and the share capital copy are accepted |
| 3. Is all of it there? | Every paragraph and table row in the PDF's note is looked for in the app's note |
| 4. Was anything added or repeated? | Every paragraph in the app's note is looked for in the PDF |
| 5. Are the tables right? | Each amount is checked with its row name, column heading, sign and unit. Swapped years fail, even though every number is present |
| 6. Does it look right? | A person looks at a sample |

- Each missing passage is marked **lost** or **misplaced**, because the two need different fixes.
- Spacing and letter case are ignored. Numbers, brackets and minus signs are not.
- **Content is judged against the PDF. Placement is judged against the workbook.** A person's shortened note
  therefore does not make a full note look wrong.
- A scanned PDF has no text to check against. Its notes are compared with the workbook where the workbook is
  complete, and otherwise marked "not checked". They are never counted as passed.
- No AI gives a score. Copilot may suggest why a note failed, and may say "cannot tell".

This changes the decision of 18 November 2026 that note wording is not compared. The change is for evaluation
only. The app's own comparison screen stays as it is.

## 6. When the app and the workbook disagree

The kit makes a sheet with the page where giving it does not show whose answer it is, answer A and answer B, without saying which is the app's. The reviewer picks
A, B, both fine or neither. Only material differences are listed, plus a small random sample of apparent matches
to catch mistakes in the scoring itself.

Two numbers are reported: agreement with the workbook, and correct after settling.

## 7. Did a change help?

Old and new versions run on the same filings and are compared filing by filing. The saved runs show a figures
score moves about 2 points by chance. On that basis, one run of each version would detect:

| Filings | A 2-point gain | A 3-point gain | A 5-point gain |
|---:|---:|---:|---:|
| 10 | 31% of the time | 58% | 93% |
| 25 | 60% | 92% | almost always |
| 40 | 82% | 99% | almost always |

These are estimates from three easy documents. The pilot will give better ones.

- The verdict is **better, worse or cannot tell**. "Cannot tell" is a normal answer.
- More wrong figures that were not flagged than before block the change, whatever the average says. (Until 28 December
  2026 any single new one did. See section 13.)
- A run that fails or stops counts against the score.
- Fifteen exam filings with no serious failure still allow a true failure rate of up to 18%. The exam is a
  warning light, not proof.

## 8. What Copilot does

A skill file at `.github/skills/evaluate-agents/SKILL.md`, a place Copilot in VS Code looks for skills. It has four jobs: add a filing,
run a round, explain the misses, compare two rounds. Every job is also one plain command, so the kit works without
Copilot.

**Copilot may read client documents** (owner, 28 December 2026), so it reads the practice cases to explain misses. It
stays out of the exam cases and the file that says which answer is the app's. Copilot sends what it reads to an outside
service. GitHub's exclusion setting covers VS Code on Business and Enterprise plans, but GitHub says it is "not a
filesystem security boundary". What the commands print is still only case numbers, field names and counts.

## 9. Keeping client data in

- This repository is public. The enterprise copy pulls only: no saved sign-in, and pushing switched off.
- Data, results and logs all sit in the restricted folder. A data folder inside any git repository is refused.
- The runner refuses to start on client filings unless the model route is the company gateway.
- What leaves is one page of totals, with no names, amounts or document text. The firm must agree to it.

**Bringing a lesson home.** Describe the pattern in general words, such as "a table that continues on the next page
loses its last rows". Rebuild it at home with a made-up report, or find it in a public annual report. Fix it here,
push, pull at work and run again.

**Azure.** Rounds run on the enterprise machine, not Azure. After a deploy, put two or three filings through by hand
and open one filled workbook in mTool.

## 10. Build order

| Step | What | Done when |
|---|---|---|
| 1 | Fix the ruler | Every fault in section 2 lowers the score |
| 2 | Drop in a PDF and workbook and the case is built automatically. The runner uses it, runs on Windows and keeps data outside the repository | A made-up pair is built and scored on the Mac, then one real pair on the enterprise machine |
| 3 | Notes scoring | It catches every fault planted in a set of notes, and passes the good ones |
| 4 | Pilot with 10 filings | A person checks 3 filings by hand and agrees with the scores |
| 5 | Copilot skill | Copilot runs a round and reports it without help |
| 6 | Grow to 40 | The exam group is in use |

Stop after step 4 and decide whether the results are worth growing.

**Cost.** Recent runs on Claude Haiku 5.5 cost $0.10 to $0.21 a filing and took 2 to 4 minutes of agent time after
reading. Client reports are often longer, and the enterprise model may differ.

## 11. The Codex review

Verdict: fix first. It agreed with the central decision.

**Taken:** a confirmed list of notes from the PDF, table amounts checked with row, column and sign, two figure
scores so invented figures count, the workbook as evidence, "cannot tell" as a verdict, wrong and not flagged,
gateway-only running, notes before the Copilot skill, and planted faults to test the notes scoring.

**Not taken:**

- *Build a new runner for accounts, setup, questions and the job worker.* `scripts/benchmark.py` already does these.
  The Windows fault is real.
- *Make a second, uncorrected run the main measure.* The runner records every setup correction, so one run shows
  both. A filing that needed a correction is not counted among those that "needed no editing at all".
- *Export nothing by default.* The owner already takes results out by hand. The firm's agreement is still needed.

## 12. The reviews of the finished kit

Four reviewers and Codex (GPT-6.3-Astra), then a separate checker who tested all 35 findings against the code. All said
fix first. Everything the checker upheld was fixed.

**What they changed most:**

- Two table rows that had traded all their amounts scored as right, as did a table filed twice. A row's label and
  amounts must now stand together.
- An invented note cost nothing. It now counts as something added.
- A filing that never started scored zero. It is now listed and left out.
- A changed answer in the settling sheet was ignored or dropped the figure. The newest answer now wins.
- A file open in Excel could strand its PDF, and the error printed the client's file name.
- Temporary copies of client files went to the computer's own temporary folder. They now stay in the data folder.
- Several years of one company counted as separate evidence, and any one of five measures could say "better".

Codex then checked the fixes and found eight leftovers, among them wrapped rows that could still trade amounts and two
ways a client's name could reach the terminal. All eight were fixed, each with a test. Those last fixes were not
reviewed again.

**Not taken:**

- *Treat a company or year end not found in the PDF as a problem.* A name split over two lines would block true pairs.
  It stays a note beside the pair.
- *A stricter range for every measure.* With 15 to 40 filings nearly everything would be "cannot tell". Two headline
  measures were named instead.
- *Move an exam case to practice once settled.* Exam cases are left out of settling. Their workbook mistakes lower both
  rounds alike.

## 13. The second reviews of the finished kit

Codex (GPT-6.3-Astra) and Gemini Neon each reviewed the kit on 28 December 2026 without seeing earlier reviews. Both
said fix first. Each finding was checked against the code, and each fix has a test that fails on the old code.

**Found by both, and fixed:**

- An amount in the wrong year's column passed when the other year was blank. Blank cells now keep their place, in the
  app's note, the workbook and the PDF. On four rounds of saved real filings this raised no false alarm.
- Two cells with one label, such as the opening balance of two equity columns, shared one line in `settle.xlsx`, so an
  answer could change the wrong figure.
- A heading printed as "Note 5", over two lines, or reworded in `cases.xlsx` was not found, and nothing said so.

**Found by one, and fixed:**

- A company's proxy setting could have carried each report over the network on its way to the private server.
- Filing any text for a note that cannot be measured raised the score.
- Notes filed together failed when right, and an invention inside them passed.
- Words a person had ruled out still passed.
- One company under two spellings counted as two. A person's spelling now decides.
- Links to single files, network drives, unknown answers in `cases.xlsx`, and "nan" typed as an amount are refused.
- "Needed no editing" could count an unfinished filing. Checking this showed that "Not read" was never zero, because
  mTool's own marker cells were counted. The app's own comparison screen had the same fault.

**The rule that blocks "better" changed.** Codex wanted it stricter, Gemini said it would block nearly every change,
because the agents vary from run to run. Both are met by comparing how many wrong figures nobody was pointed to, not
which cells they are in: a rise blocks, a fall does not.

**Codex then checked the fixes** and found eight leftovers, all fixed with tests: a row of "RM" or a column of note
numbers upset the new column reading, notes filed together could still hide a fault in one of them, and rounding could
hide a small rise. Those last fixes were checked on the saved real filings, not reviewed again.

**Not taken:**

- *The database may not reopen after Windows stops the server.* Tried with a server stopped by force: it reopens. Not
  tried on Windows itself.
- *Read each workbook once, not three times.* It is a small part of the time, and would change the app's own readers.
- *Compare tables by position on the page in place of the text rules.* The columns are now used, and the text rules
  still handle rows that wrap.

## 14. Gemini Neon's review of those fixes

It reviewed the kit again on 28 December 2026 and said fix first. All six findings were real and are fixed, each with a
test:

- The answer "Yes, as it is" held a comma, which Excel splits a dropdown at, so nobody could have chosen it. It is now
  "Yes as it is", and the kit refuses to build a dropdown with a comma in it.
- Differences in the statement of changes in equity named the Excel column ("C") and not its heading.
- An amount could pass under the wrong entity in a table of four columns, and one could pass where the report has a
  dash when only the workbook was there to check against.
- Columns were lost under years set in the middle, rows of "%" or "Units", or a wider table below a narrower one.
- Rewording a note's title in `cases.xlsx` marked the app down for the report's own title.
- A note filed as "Notes 3 and 4" was counted for note 4 only.

Links inside a pair's folder are now refused too. On nine saved filings of the test documents every score is unchanged.

**Not taken:** rebuilding the column reading in two passes. The four faults had small causes, and the real filings show
no false alarm. If work's PDFs bring more of them, that is the next thing to do. These fixes were not reviewed again.

## 15. Codex and Greptile on the pull request

They reviewed it on 28 December 2026. Fixed, each with a test:

- A note's heading printed at the top of three or more of its pages was taken for a running header and removed
  everywhere, so the note could not be checked. Its first place now stays.
- A note taken out of its field still counted as filed, though mTool never gets it.
- A filing where a setup question was answered counted as needing nothing edited. The misses now name the question.
- Wrong figures nobody was pointed to were left out, unsaid, for a filing that finished only in the new round. The
  comparison now gives their number.

**Not taken:** letting those figures block "better". A filing that failed is no better than one with a wrong figure
that nobody was pointed to, so fixing a failure would hardly ever count as a gain.

A separate reviewer then checked these fixes and found two faults in them, both fixed: a heading that starts halfway
down a page was kept twice, and in the app a sub-heading could be taken for the note's start on the same page.
