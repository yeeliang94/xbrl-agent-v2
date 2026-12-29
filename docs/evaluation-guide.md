# Evaluation guide

How to measure the app on filings your team has already done. Why it works this way is in `docs/evaluation-plan.md`.

It needs a PDF of the final report and the mTool workbook a person filled from it. It files each PDF through a private
copy of the app, then compares the result with the workbook and with the PDF.

## Before the first run at work

1. Copilot may read client documents (owner, 28 December 2026). Its skill lets it read the practice cases, and keeps it
   out of the exam cases and the file that says which answer is the app's. **A skill is an instruction, not a lock.**
2. Results stay at work unless the firm agrees otherwise. The one page made to be shared is `summary.md`: scores only,
   with no client names, amounts or wording.
3. Switch off pushing on the work machine:

```bash
git remote set-url --push origin DISABLED
```

4. Make a restricted folder outside the repository, **on the computer's own drive**, and point the kit at it. A network
   drive is refused, because the app's database does not work there. In PowerShell:

```bash
setx XBRL_EVAL_DIR "C:\restricted\xbrl-evaluation"
```

Commands below start with `venv\Scripts\python.exe scripts\evaluate.py` on Windows.

## Adding filings

1. Put each PDF and its workbook in `inbox`, each pair in a folder of its own. Pairs with the same file name also work.
   For typed PDFs the kit can also match loose files by company and amounts.
2. Run `add`. The kit reads the standard, level, unit, year end, layouts, figures and notes from the workbook.
3. Open `cases.xlsx`:
   - **Cases:** is this the right pair, and the final report? Check its level, unit and year end too. Answer Yes or No
     in the last column. A scan cannot be checked by the kit, so look at it yourself. After a No, both files go back to
     the inbox.
   - **Company:** write the name the same way for every year of one company, also after a change of name. The kit counts
     one company once, and keeps it wholly in practice or wholly in the exam.
   - **Notes:** correct the list of notes against the PDF. This list is what "complete" is measured against, so a note
     missing from it is never missed. Give each note its first and last page.
     If `confirm` says a note's heading was not found, correct its title or page. If the PDF prints it in a way the kit
     cannot read, answer "Yes as it is": that note is then not checked against the PDF.
   - **Not used:** files left in the inbox, and why. Close files in Excel before you run `add`.
4. Run `confirm`.

The first ten cases are for **practice**. After that, new companies go to the **exam** until it holds four in ten.
You see exam cases as totals only. Reading their misses would make them practice.

## Running and reading a round

`run --label NAME` files the practice cases, one after another. Add `--group exam` or `--cases case-001,case-004` to
choose others. `--repeat 2` files each case twice. The private copy starts with your app's own settings and firm
guidance; the first line printed says so. If a filing passes the time limit, the ones after it do not start. They are
listed, not scored. Run the same label again to file only those, or a new label if it refuses.

| In the round's folder | What it is |
|---|---|
| `summary.md` | Totals only |
| `detail.xlsx` | Every practice miss, with amounts and wording. **Client data** |
| `scores.json` and the rest | The app's own records. **Client data** |

**Figures**

| Measure | Meaning |
|---|---|
| Recovered | Of the cells the person filled, the share the app got right. A missed statement is zero |
| Correct as submitted | Of the cells the app filled, the share that are right. Invented figures lower it |
| Wrong and not flagged | Wrong figures that For review does not name, nor any failed check on a total above them |
| Not read | Workbook cells the kit could not read. They are in no score |

**Notes**

| Measure | Meaning |
|---|---|
| Found | The app filed something for this note |
| In the right field | The same field as the workbook, or one you settled. The share capital copy is allowed |
| Complete | Every line of the PDF's note is there |
| Nothing added or repeated | Every line of the app's note is in the PDF's note. A note that is nowhere in the PDF counts against this |
| Amounts right | No line with amounts is missing, changed or invented. Swapped years fail, also when the other year is blank |
| Ready without editing | All five passed. Only typed PDFs can pass |
| Text kept | The share of the note's words the app kept |
| Not in the list | Notes the app filed that your list does not have. Either the list is short or the app made one up. `misses` says which |

**A scanned PDF has no words to check against.** Its notes are compared with the workbook instead, which cannot show
what was added. They are counted as "could not be fully checked", never as ready.

**One limit in tables.** When a PDF's columns cannot be made out, one amount beside a blank can sit in the wrong column
unnoticed. Look at a few tables with blanks yourself.

"Every figure and note checked and nothing to edit" on the summary covers figures, notes and setup only.

The kit does not check how a note looks, or the directors' report and the other report fields. Look at a few yourself.

## Settling disagreements

The workbook can be wrong too. `settle NAME` writes `settle.xlsx`:

- **Pick:** two answers, without saying whose. Choose A, B, Both or Neither, and type the right amount for Neither.
- **Words:** should the note hold these words?
- **Spot checks:** a few answers that agree. A No means the app and the workbook are wrong together. Type the right
  amount beside it if you know it. If not, the cell is left out of the score.

Then run `settled`, and `score NAME` to use the answers. They are kept with the case, so nothing is asked twice. To
change your mind, change the sheet and run `settled` again.

Exam cases are never in this sheet. A mistake in an exam workbook therefore lowers every round alike, which leaves the
comparison between two rounds fair.

## Did a change help?

Run a round before the change and one after it, on the same cases. Then `compare OLD NEW`.

- **Better** or **worse** means the change is larger than chance would explain. **Cannot tell** is common with few cases,
  and is always the answer under five companies. Several years of one company count as one.
- Only two measures can make a change better: figures recovered and note text kept. The other four can only make it
  worse. With six chances to win, luck alone would often look like progress.
- More wrong figures that nobody was pointed to than before block the change. The page shows both counts. Those on
  filings that finished only in the new round are shown apart and block nothing.
- Both rounds are scored again first, so they use the same settled answers.
- Repeats reuse the pages already read, so `--repeat` shows how the agents vary, not how reading varies.

## Bringing a lesson home

Take the pattern, not the document: "a table that continues on the next page loses its last rows". Rebuild it at home
with a made-up or public report, added with `add --test`. Those may run without the company gateway. Client filings may
not, so never use `--test` while a client file is in the inbox.

## When something goes wrong

A command that fails prints one plain sentence. The full error is in `errors.log` in the data folder. **Client data:** it
may hold file names or wording, so it stays at work. Copilot may read it there.
