# Restyle issues, 6 December 2026

Found by measuring every screen in the browser and by three agents inspecting
full-resolution screenshots of 36 screens and states against `docs/design.md`.
Each line: what is wrong, the rule it breaks, and the cause where known.

## Every screen

1. **High.** The page title starts 24 left of the panel titles, and the header's buttons (Prepare mTool file, New run, Try again) end 24 right of the panel content edge. Rule: page title and panel title start on one line; the primary button ends on the panel's content edge. Cause: `.page-header` has no 24 inset (`styles/base.css`).
2. **High.** Right-hand items in a run's main panel end about 11 short of the content edge (Checks statuses, the report Page column, Placement "Empty", Guidance "Add", "Last year"), while the header controls above end on it. Cause: `scrollbar-gutter: stable` on `.wb` (`RunPage.css:22`) with no matching gutter on the header row.
3. **Medium.** Sidebar words start 16 from the window, not on the 24 page edge. Cause: `.nav` padding 8 plus item padding 8 (`AppShell.css`).
4. **Medium.** Sidebar group names (Statements, Reports, Notes) and "Version 0.1.0" are 12px muted labels. Rule: 12 is for status labels and counts only; no small labels or small print.
5. **Medium.** A sidebar item ("Issued capital") is cut in half above "Report an issue".
6. **Medium.** The "DE" avatar is a circle. Rule: the only round shapes are the switch and its knob.
7. **Medium.** Sidebar counts (2, 1, 4) are bare digits, not the count label; they don't match the orange count on "For review".
8. **Low.** Disabled buttons show a grey filled box. Rule: unavailable is muted words.
9. **Low.** Empty-state sentences have no full stop and no action ("No comments", "No activity", "No guidance", "No filled workbook", "No runs match").

## Financial statements

10. **High.** Statement rows are 38 high, and rows with a status label 40. Rule: 36. Cause: `.lab-btn` padding 8 all round plus the 22 line height (`RunPage.css`).
11. **High.** Digits end 16 in from the column end, not 8. Cause: cell padding 8 plus the 8 bracket slot; the header copies it.
12. **High.** Subtotal rules draw over the sticky header while scrolling. Cause: rule `::before` z-index 1 equals the header's.
13. **High.** No double rule under the final total when rows follow it (Profit or loss repeats "Profit for the year"; Template view has rows after "Total equity and liabilities"). Cause: the rule needs `tr.tot.rule:last-child`.
14. **Medium.** The sticky header's line breaks between the name column and "This year", and starts 8 left of the content edge. Cause: the `.split` column's 24 transparent border.
15. **Medium.** The 28 Redo icon button sits beside the 36 view switch and dropdown. Rule: never 28 beside 36. Its padding is 6.
16. **Medium.** The toolbar shifts about 4 when switching As printed / Template, because the dropdown's width follows its word.
17. **Medium.** Panel titles have a 24 line height, not 22.
18. **Low.** The hover and chosen figure box spans the full column, about 24 past the digits on the left and 16 on the right.

## Side panel

19. **High.** For review rows don't stretch, so "Check failed", "Unsure" and "22 alike" end on three different right edges. Cause: `button.nyi` shrinks to its words.
20. **Medium.** For review rows are 40 apart; "Show each / Accept all" sits 8 under the last row, so it reads as part of it.
21. **Medium.** Source tab with nothing chosen repeats the statement name as a title. On the notes screens the Source tab is completely blank.
22. **Medium.** Activity says "No activity" centred, yet shows a "Cost and time" row below it.

## Checks, guidance, compare, reports, notes

23. **Medium.** Checks: "Warning" is a grey label, so it is unclear whether to act. "Failed" here, "Check failed" in For review.
24. **Medium.** Guidance: the panel title "Guidance" is followed by "Guidance for this company"; about 67 between sections, off the scale.
25. **Medium.** Compare: "Attach workbook" is a 28 button in a header where other screens use 36.
26. **High.** Directors' report and the other reports: "Not found in the document" sits under the title as a caption, then a full table of blank Value and Page cells. Blank cells should be dashes.
27. **Medium.** Reports: wrapped rows are closer together than single-line rows; the Value column moves between screens.
28. **Medium.** Placement map: middle-dot separators and muted secondary text; the first row repeats "Corporate information" twice; "Mandatory fields with no note" is neither a title nor a header, with about 74 above it.
29. **High.** Notes screens: one empty sentence on a large blank A4 page in a grey well that runs past the panel and scrolls sideways.

## Runs, new run, setup, dialogs

30. **Medium.** Runs: a hovered row hides its status label (same grey). The draft row has empty cells. The delete icon and "1–2 of 2" end 8 short of the content edge.
31. **Medium.** New run: the drop zone has a dashed border; the panel stops at 880 while Runs is full width.
32. **High.** Setup: "Try again" ends 280 right of the panels. The log says things twice ("Read page 3 of 3." / "Read 3 of 3 pages."). A wrapped line's time sits between its two lines. "Replace" is a 28 button in a plain panel.
33. **Medium.** Prepare mTool file dialog: "Choose template" is a 28 button above 36 buttons; title says "Prepare mTool file", button says "Fill template"; focus ring shows on Cancel on open.
34. **Medium.** Report an issue dialog: "Run" and "Screenshot" labels sit left with values pushed right, while "What went wrong" sits above its field. Rule: in a dialog the label sits above its control. "Attach a screenshot" is a 28 button.

## Settings

35. **Medium.** Form labels are ink, not muted.
36. **Medium.** General: the "Bold totals" switch and "Download" buttons hug the right edge instead of starting on the control column; Downloads are 28.
37. **Medium.** Panel width jumps between tabs (880 on Account, General, System; full width on Users, Audit log, Issues).
38. **Medium.** Titles in a row with a button sit about 6 lower than other titles.
39. **Low.** Panel titles repeat their tab name (Users, Audit log, Issues); the Account panel's title is the person's name.
40. **Low.** Labels and controls sit about 590 apart, leaving an empty middle.

## Status after the fixes (6 December 2026)

Checked by re-shooting all 36 screens and three agents' inspections.

**Fixed:** 1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15, 16, 17, 19, 22, 24, 25, 26, 27, 29, 30 (but the delete icon), 31, 34, 35, 36, 37, 38, 39, 40. Scroll bars: thin, light, darken only under the pointer (new rule in design.md, Behaviour).

**Partly fixed:**
- 2: the header and the rows now end on one line, 11 short of the panel's content edge. That room is the scroll bar's, so the edge does not jump when a list starts to scroll. Kept on purpose.
- 13: the double rule now sits under the last total. On Template view and on Cash flows the last ruled total is not the statement's final total ("Cash at end of year", "Total equity and liabilities" with sub-sheet rows after it). Needs a rule for which total is final.
  Owner chose B (7 December 2026, on the "Restyle open issues" canvas): no double rule in Template view; As printed keeps it under the final total. Built 7 December 2026.
- 14: the sticky header line no longer breaks, but starts 8 left of the content edge.
- 18: owner keeps today's look for now (7 December 2026, on the "Restyle open issues" canvas).
- 20: owner chose A (7 December 2026, on the "Restyle open issues" canvas): For review rows 44 high and touching; Show each and Accept all are full-size buttons, 24 below the list, on the right edge, as a group of their own. Built 7 December 2026.
- 21: the statement Source tab with nothing chosen shows a comment box for the statement. Kept: it is the only place to comment on the statement as a whole.
- 23: "Warning" is now the orange "Review required". "Failed" (Checks) and "Check failed" (For review) still differ.
- 28: the dots and the repeated row are gone. "Mandatory fields with no note" is still plain text.
- 32: "Try again" and "Replace" are fixed. The log's repeated lines come from the server's events.
- 33: "Choose workbook" is 36. The title "Prepare mTool file" and the button "Fill workbook" still differ; the focus ring on Cancel when the dialog opens is the browser marking where the keyboard is.
  Owner chose B (7 December 2026, on the "Restyle open issues" canvas): the dialog title is "Fill mTool workbook" and its button "Fill workbook"; the header button that opens it says "Fill mTool workbook" too. Built 7 December 2026.

**New and fixed:** the password form now uses the Settings label column; report rows sit at the top of a wrapped field name; "Drop a PDF, Word or Excel file." has its full stop; notes sheets with nothing found say "The agents found no notes for this sheet."

**Fixed after review:** a figure's comment mark now survives on the final total; the double rule is worked out from all the statement's lines, not the filtered ones; a Settings list that fails to load keeps its red sentence; a note that is still loading no longer says "Pick a note"; placement map rows are 36; the sidebar fade is 16, so the last item no longer looks disabled.

**Open from review:** the Settings form layout is picked by page shape, not by a class on each row; the side panel's content starts 24 below the main panel's first row.

**New, not fixed:** the figure's Source tab title repeats the Field dropdown's value; "Differs from report" is a grey label (a choice to make: is it an act-now item?).

## Decisions built, 7 December 2026

Decided by the owner on the "Restyle open issues" canvas and built the same day:

- 13: Template view has no double rule; As printed keeps it under the last ruled total. (Cash flows in As printed may still end on a line after "Cash at end of year"; not checked against a real cash flow.)
- 14: the line under the sticky header starts on the content edge.
- 18: kept as it is, for now.
- 20: For review rows 44 high and touching; Show each and Accept all full size, 24 under the alike row, as their own group.
- 23: "Check failed" on the Checks page and in For review.
- 28: "Mandatory fields with no note" sits 48 below the notes. The mTool-order group headings keep 24.
- 32: the setup log's closing line is "Reading done." (or says how many pages could not be read), not a repeat of the last page line.
- 33: "Fill mTool workbook" on the header button and dialog title; the dialog's button "Fill workbook"; server messages say "fill the mTool workbook".
