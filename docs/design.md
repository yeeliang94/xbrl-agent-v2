# design.md — how the browser app looks and behaves

Read this before you design or change any screen in `web/`.

**Status: the owner approved this version on 5 Dec 2026.** It applies the
owner's taste principles (`~/.agents/taste/`) to this product. Where this
file is more specific, it wins. `web/src/styles/tokens.css` and the shared
parts in `web/src/components/` hold these values. The changes from the
30 Nov version are listed at the end.

The visual board is "XBRL Agent design system v2" in Claude Design:
https://claude.ai/artifact/Qtj9T2mxaLUz16THSzCPW1. It shows each rule below
drawn, with the old look beside the new where they differ.

## Purpose

These five answers settle most design choices. Hold to them on every screen.

| Question | Answer | So |
|---|---|---|
| Who uses it, how often | Accountants who know MBRS and mTool, working in it for hours at filing time | Dense tables, keyboard shortcuts, no guidance text on screen |
| What is at stake | A wrong figure goes into a statutory filing with SSM | The agent proposes, the person decides. Red only for failures. Totals never forced. Every change traced |
| Character | Calm, exact, like a well-set financial report | One accent, quiet movement, neutral wording |
| What a visit looks like | A long session checking figures against the PDF | Figures loudest, stable layout, nothing that tires the eye, summary of what needs you first |
| Where people wait | Reading the upload (seconds), a run (several minutes), a redo of one statement (a minute), filling the mTool workbook (seconds) | Each wait says what is happening, and finished work can be checked while the rest runs |

## The feel

Clean, light and quiet, like a printed set of accounts. The figures and the
next action are the loudest things on screen. Labels, frames and history
step back. Every element earns its place by helping someone act; "it looked
empty" is not a reason.

## Foundations

Every value is a CSS variable in `tokens.css`. Never type a hex, pixel size
or font into a component. The values below are the whole set. Adding one
needs the owner's agreement.

### Colour

Each colour has one job.

| Token | Value | Job |
|---|---|---|
| `--bg` | `#F4F5F7` | The page, the sidebar, a hovered row |
| `--panel` | `#FFFFFF` | Panels, dialogs, menus |
| `--chosen` | `#E8EBEE` | The chosen row, the chosen segment (new) |
| `--line` | `#E4E7EA` | The edge of a floating thing, a spreadsheet's grid |
| `--edge` | `#D0D5DA` | Control borders |
| `--faint` | `#8D969F` | An empty line, a sheet's row and column names |
| `--muted` | `#5F6B76` | Labels, table headers, secondary text |
| `--ink` | `#1F2328` | Text, the current tab, a switch that is on |
| `--accent` | `#D04A02` | Act here (see below) |
| `--accent-hover` | `#B84102` | The primary button under the pointer |
| `--accent-text` | `#A83B00` | The word in a "Review required" label |
| `--accent-soft` | `#FDF1EA` | The tint of a "Review required" label |
| `--err` | `#B42318` | Failure text |
| `--err-soft` | `#FDECEA` | The tint of a failure |

- **Orange means "act here", and nothing else.** It appears on the one
  primary button, a "Review required" label, a figure's comment mark and the
  count of items that need you. Being where you are is not acting: the
  current tab, a switch that is on and a chosen row or figure are ink and
  grey. A screen where orange marks something the person need not act on is
  wrong.
- **Red is for failures only.** No green and no amber. A complete run is a
  grey word; success needs no colour.
- **No black surfaces.** The darkest thing on a screen is the text. The
  toast is the one dark surface, because it floats over everything.

### Type

The font is the computer's own: Segoe UI on Windows, Helvetica Neue on a
Mac, Arial as the fallback. Nothing is downloaded.

`font-family: "Segoe UI", "Helvetica Neue", Helvetica, Arial, sans-serif`

Three sizes and no others:

| Size / line height | Use |
|---|---|
| 20 / 28 | The page title, one per page |
| 14 / 22 | Everything else, section and dialog titles included |
| 12 / 16 | Status labels and counts only |

**Two weights, and semibold is rare.** Semibold is for the page title and
for section and dialog titles. Nothing else is bold: not a statement's
headings, not its totals (the total's rule marks it), not a card's name,
not a button. Figures use tabular numbers, so digits line up in columns.

**Content is loud, labels are quiet.** A value is ink; its label is muted
and never larger or heavier than the value.

### Spacing

Four values: 8, 16, 24, 48. Each has one job, and the gaps step up so
groups read as groups.

| Gap | Between |
|---|---|
| 8 | Things that belong to one item: an icon and its word, a word and its count, a label and its control, buttons side by side |
| 16 | Items inside one group: rows, fields, paragraphs, a title and its content |
| 24 | Groups: panels, panel padding, the page edge |
| 48 | Major sections of a long page |

The same values pad controls: 8 or 16 across, never 12. A part's own inner
details (a switch's 2px inset, a hairline) are drawn sizes, not gaps.
If a screen looks cramped, remove something. Do not shrink the gaps.

### Separating things: space and fills, not lines

Owner's call on 1 Dec 2026: the many row and border lines felt busy. Things
are grouped by space and by soft grey fills.

- **Panels** are white on the grey page, with no border and no shadow.
- **The sidebar** sits on the page grey, with no line on its edge. The
  current item has the `--chosen` fill.
- **Tables** have no lines between rows. The header row is muted words on
  the panel. Rows are told apart by their height and by the grey fill under
  the pointer. A long list may use a `--bg` fill on every other group, never
  on every other row.
- **A tab bar** has no rule across its full width. The current tab has a
  2px ink underline.
- **A financial statement keeps its report's own rules,** because there
  they carry meaning: one thin `--muted` rule above a subtotal, and, in
  As printed only, a double rule under a statement's final total. Template
  view runs on into sub-sheets, so it keeps only the single rules. No other
  row or column lines.
- **Two exceptions keep their lines.** A spreadsheet view draws Excel's grid
  in `--line`, because it is a picture of a sheet. A note drawn on mTool's A4
  page keeps the printed page's own lines.
- **Floating things** (menus, dialogs, hints) keep a `--line` border and one
  soft shadow, `0 4px 16px rgba(31, 35, 40, 0.08)`, because they sit over
  other content and need an edge.

### Corners

Two radii and no others:

- **6** for controls: buttons, fields, dropdowns, menu items, status labels,
  toasts and highlighted rows.
- **10** for containers: panels, dialogs and menus.

No pills. The only round shapes are the switch and its knob.

### Heights

- 36 for every control: buttons, fields, dropdowns, menu items and sidebar
  items.
- 28 for the compact button and the icon button. Only inside a table row, a
  toolbar or a card. Never beside a 36 control.
- 44 for a records table row. 36 for a statement row and a table header.
- 64 for the page header and the sidebar's top row, so the page title and
  the app's name sit on one line.
- 24 for a status label and a count.

## Alignment

Alignment is exact. A near miss of one to four pixels is a bug, the same as
a wrong figure: it is why a page feels untidy when nobody can say why. Every
rule below can be measured, and every screen is measured before it is
shown (see "Checking alignment").

### The edges of a screen

A screen has a small set of named edges. Text starts or ends on one of them,
and on nothing else.

| Edge | Where |
|---|---|
| Page edge | 24 in from the window, left and right |
| Content edge | 24 inside a panel, dialog or menu, left and right |
| Indent | One step of 16 in from the content edge, only for a line that belongs to the total under it |
| Figure edge | The right end of the digits in a figure column |

- **At most four text start lines in a panel outside its tables:** the
  content edge, one indent, and up to two column starts. A table adds one
  line per column, and each column's header and cells share it. A fifth
  line needs a reason written beside it in the prototype.
- **The page title, a panel's title, its first row and its first column's
  words start on one line.** So do the sidebar's item words and the app's
  name above them.
- **Right-hand items end on one line.** The primary button in the page
  header ends on the panel's right content edge below it. A table's last
  column, a form's controls and a dialog's buttons end on the content edge.

### Words line up, highlights stick out

There are two kinds of box, and they align differently.

- **A highlight sticks out.** A fill that appears behind text (a hovered
  or chosen row, a highlighted figure, a quiet button, a menu item) has
  padding of 8 that reaches outside the content edge, a negative margin
  of 8. Its words stay on the same line as the plain text above and below.
- **A control sits on the edge.** A box with a border or a solid fill (a
  field, a dropdown, a primary or secondary button, a status label) puts
  its box on the content edge, like a block of text. A field's label starts
  on the same edge as the field's border.
- **An icon button at an edge** is a highlight: its icon, not its box,
  lines up with the text above it.

### Rows: one centre, one baseline

- **One height per row.** Controls side by side are all 36, or all 28 in a
  table row. A 28 control never sits beside a 36 one.
- **Boxes centre, text shares a baseline.** Boxes in a row (a button, a
  field, a status label, a switch) share one centre line, set on the row
  with `align-items: center`. Text of different sizes side by side, such as
  a 20 title and a 14 line, shares a baseline (`align-items: baseline`).
- **An icon sits on the middle of its word's line,** not on the top of the
  letters.
- **No nudges.** No `top`, `margin-top` or `translate` on one item to fix
  its position. If one item needs a nudge, the row is built wrong.

### Figures

- **Digits line up, brackets hang.** In a figure column the last digit of
  every figure sits on the figure edge, 8 in from the column's end. A
  negative figure's closing bracket sits in that 8 slot, so (1,284,500) and
  1,284,500 end their digits on the same line, as in a printed report. The
  column header and a dash for a missing figure end on the figure edge too.
- **Tabular numbers everywhere a figure appears,** so every digit has the
  same width.
- **Every rule in a column starts and ends on the same lines:** it spans
  the column's width less the 24 gap before it, whatever the figure's
  length.
- **A wrapped line name keeps its figures on the last line,** as a printed
  report does, and its second line starts on its first line's edge.

### Panels and forms

- **Shared top line.** Side-by-side panels start at the same height, their
  titles share a baseline and their first rows share a line.
- **One label column per form.** On a page form (Settings, setup) every
  label sits in one left column of one width, and every control starts on
  one line and is one width. In a dialog or the login card the label sits
  above its control.
- **Buttons at the bottom right,** the primary last, ending on the content
  edge.
- **Words left, numbers right, nothing centred** except a button's word and
  a lone sentence in an empty space.

### Spacing that holds alignment

- **Gaps are set on the parent** with `gap`, never margins on one child.
- **Only the scale's values** (8, 16, 24, 48). A position that needs any
  other number means the layout is wrong; fix the layout.

### Checking alignment

Run these on every screen and every state (empty, full, long names, an
open menu, a dialog) before showing it:

1. **Run `docs/alignment-check.js`** in the browser on the screen. It lists
   every pair of text edges 1 to 4 px apart in one container, every row
   whose items are 1 to 4 px off one centre line, any panel with more than
   four text start lines outside its tables, and any gap off the scale. The result must be "No
   near misses found." A finding is fixed in the layout, not excused.
2. **Look along each edge** in a screenshot zoomed to 200%: the page edge,
   each panel's content edge, each figure edge. Every start and end sits on
   it.
3. **Check one row of every kind** zoomed in: a table row, a statement row
   with a negative figure, a form row, a dialog's buttons, the page header.
4. **Say in the report** which screens and states were measured, and any
   that were not.

## Shared parts

One part per job. Reuse a part before adding one. The shapes and behaviour
follow widely used libraries (Radix, shadcn/ui, Fluent, Carbon), so they
feel familiar. The patterns are borrowed; no library is installed.

| Job | Part | Look |
|---|---|---|
| Any action | `Button` | Primary (orange fill, one per view), secondary (white, grey border), quiet (text only). Normal and compact. |
| Icon-only action | `IconButton` | 28 square, with an `aria-label` and a `Hint`. When it cannot act it is marked unavailable (`aria-disabled`), so focus stays on it. |
| A name or a reason on hover | `Hint` | A name hint (ink label) for an icon button, or a card hint behind a mark. See "Hints". |
| On or off | `Switch` | Ink when on |
| Views of one thing | `Tabs` | Words on a line. The current tab has a 2px ink underline. |
| Pick one of a few | `Segmented` | Joined buttons in one grey border. The chosen one has the `--chosen` fill. |
| Pick from a list | `Select` | The browser's own customizable select in the app's look, opening a list in the `Menu` look with a tick on the chosen item. |
| A list of choices | `Menu` | White, radius 10, line border and shadow. Items 36 high, radius 6. Hover is the page grey. |
| Type text | `TextInput`, `TextArea` | White, grey border. An error turns the border red. |
| A state | `Status` | A word in a small label (see below) |
| A container | `Panel` | White, radius 10, padding 24 |
| Rows of records | `Table` | No row lines. Hover grey, chosen `--chosen`. |
| A question that blocks | `Dialog` | The browser's own `<dialog>`: title, one sentence, buttons at the bottom right. |
| A failure | `Failure` | A red-tint box with what happened and what to do |
| Nothing to show | Empty state | One short sentence and the one action |
| A quiet confirmation | `Toast` | Ink fill, radius 6, bottom centre, with Undo where the action can be undone. See "Feedback after an action". |

### Status

A status is a word in a small label, radius 6, never a pill or a dot. Grey
for every normal state (Queued, Running, Complete, Locked). Orange tint for
"Review required". Red tint for "Failed". Colour appears only when the
reader has to act.

## Behaviour

Owner approved on 1 Dec 2026, from `prototypes/review-workspace-prototype.html`
and `prototypes/fluid-prototype.html`, following Google's Modern Web Guidance.

- **Chrome and Edge only**, version 151 or later. Their newest features are
  used directly, with no fallbacks and no polyfill packages.
- **Overlays use the browser's top layer.** A dialog is a `<dialog>` opened
  with `showModal()`. A list, hint or toast is a popover. No z-index values
  for them and no portals.
- **Every state survives Windows high contrast.** Focus, the open tab, the
  chosen row and figure, a switch that is on and a status each have a
  forced-colors rule. Underlines and rules are borders, never shadows or
  fills.
- **A figure is highlighted by a fill, never a box** (owner, 6 December
  2026, `prototypes/cell-selection-prototype.html`, A2). The fill is the
  cell's own shape: from where the total rules start to the column end, the
  row's height less `--fill-inset` above and below. White under the
  pointer, on the grey row; `--chosen` when chosen. A line name under the
  pointer turns white the same way. No border and no ring round either.
  The edit field takes the fill's shape, so nothing jumps when typing
  starts. Every fill follows the row's real height, including a row whose
  name wraps.
- **A scroll area with sticky parts reserves room for them**
  (`scroll-padding`), keeps sideways swipes in itself
  (`overscroll-behavior`) and keeps room for its scroll bar
  (`scrollbar-gutter`).
- **Scroll bars stay out of the way** (owner, 6 Dec 2026). Every scroll bar
  is the thin one, with no track, no arrows and a light thumb
  (`--scroll`). It darkens to `--scroll-active` only while the pointer is
  over the area that scrolls, and it never changes width or moves the
  content. No screen draws its own thicker bar. With "more contrast" turned
  on, the thumb is `--muted` at all times.
- **A toolbar is one Tab stop.** The arrow keys move inside it
  (`focusgroup`). So do tab bars.
- **Ids come from the part**, so two parts on one screen never share one.
- **The address and the browser tab name what is on screen,** so Back,
  Forward, a reload and a shared link return to it.

### Who decides

- **The agent proposes, the person decides.** A change to a figure, a
  placement or a note that calls for judgement is offered with its evidence
  (the source page and the reason), and the person accepts it. Keeping
  connected things in step, such as a total after its lines change, happens
  on its own and is visible.
- **Keep the draft; the person commits.** Every edit saves as it is typed,
  so a reload or a failure loses nothing. A change made while one saves
  waits its turn. Filling the mTool workbook is the deliberate step that turns the work into a filing.
- **Undo for small things, ask for big ones.** Editing a figure, accepting a
  proposal or moving a placement happens at once, with Undo in the toast.
  Redoing a statement, deleting a run or replacing all placements asks
  first, in a dialog whose button names the action ("Redo statement",
  "Delete run").
- **History is kept, out of the way.** Who changed a figure, when and from
  what is one click away on the figure, never printed under every row.

### Waiting

Never a blank wait.

- **Under a second:** show nothing.
- **A few seconds** (reading an upload, filling the workbook): a spinner in
  the button that started it.
- **Longer** (a run, a redo): say which stage is running and how many
  statements and notes are done, and open each statement for review as soon
  as it is finished. The person can work while the rest runs.

### Every state is designed

Each screen is checked empty, loading, partly done, full, failed, disabled
and locked, with real-length data: a long company name, a note title that
wraps, a figure in the billions, a negative in brackets.

## Interaction and motion

Quiet and quick. Every interaction answers the person within a tenth of a
second, and movement only explains where something came from or what just
changed. Nothing moves for decoration.

### The values

The whole set. Adding one needs the owner's agreement.

| Token | Value | Use |
|---|---|---|
| `--exit` | 0.1s | Anything leaving: a menu, hint, dialog or toast fading out |
| `--enter` | 0.15s | Anything arriving, and every hover shade change |
| `--slide` | 0.2s | Something travelling: the tab underline, the switch knob |
| `--pause` | 0.4s | The wait before a hint opens on hover, and before a working sign shows |
| `--changed` | 1s | The fade of the fill on a figure that changed under the person |
| `--rise` | 4px | The only distance anything travels while it fades in |
| `--ease` | `cubic-bezier(.16, 1, .3, 1)` | The one curve: fast start, soft finish, no overshoot |

Only opacity, colour and that 4px rise move. Nothing animates width,
height, top, left or scale.

### Every control's states

Each state is drawn for every control (button, icon button, row, tab, menu
item, switch, field) and looks the same everywhere.

| State | Look | Movement |
|---|---|---|
| Rest | As drawn in "Shared parts" | |
| Hover | One shade: page grey under a quiet control or row (white on the grey sidebar, and white for a figure or line name on its grey statement row), `--accent-hover` on the primary button, `--edge` darkens to `--muted` on a field | `--enter` in and out |
| Pressed | The same shade as hover. No shrink, no press-in | None |
| Keyboard focus | A 2px ink ring, 2px outside the box (inside a table cell, 2px inside). Only from the keyboard (`:focus-visible`) | Appears at once |
| Chosen | `--chosen` fill, or the ink underline for a tab | At once |
| Unavailable | Muted words, no hover shade. Stays focusable (`aria-disabled`) and its hint says why: "Finish the run first." | None |
| Busy | A spinner where the icon would be, the word kept, the width kept. A second click does nothing | Spinner shows after `--pause` |

- **The pointer turns to a hand only on things that act.** A static row, a
  label or a figure that cannot be edited keeps the arrow and gets no hover
  shade.
- **Hover never lifts, grows, glows or adds a shadow.** Only the shade
  changes. Something that can be dragged (the panel splitter) shows its
  line and the resize pointer on hover; nothing else moves.

### Hover actions

- **The main action of a row is always visible.** Other row actions (a
  delete, a comment) may wait until the row is hovered, holds keyboard
  focus or is chosen, and then appear with `--enter`.
- **Their space is kept when hidden,** so nothing in the row shifts when
  they appear.
- **A hover action is never the only way.** The same action is in the
  opened record or its menu.
- **Hover never opens a menu or a panel.** Menus, dropdowns and panels open
  on a click or a key.

### Hints

A hint names an icon button, or gives the reason behind a mark on a figure.
It is the app's tooltip, and there is one kind of each.

| | Name hint | Card hint |
|---|---|---|
| For | An icon button: its name and its shortcut key, "Comment  C" | A mark on a figure or a review item: the doubt, the comment, the reason |
| Look | Ink fill, white 12 text, height 24, padding 0 8, radius 6 | White, line border, the floating shadow, radius 10, padding 16, at most 300 wide, 14 text |
| Opens | After `--pause` on hover; at once on keyboard focus | Same |
| While one is open | Moving to a neighbour opens the next at once, with no second pause | Same |
| Closes | `--exit` after the pointer leaves; Escape | The pointer can rest on the card; it closes `--enter` after the pointer leaves both |
| Place | 8 below its trigger, centred on it; above when there is no room (anchor positioning) | Same, its right edge on the figure's right edge |

- **No hint on a button that has a word,** a field, or a label. If a label
  needs a hint, rewrite the label.
- **A cut-off name shows its full text in a name hint.** That is the only
  other use.
- **A hint is never the only place a fact lives.** The figure's detail
  panel holds the same doubt, comment or reason.
- **No arrows, no delay on keyboard focus, no hint on a touch of the
  page.**

### Feedback after an action

- **Something visible changes within 0.1s** of every click or key: the
  value, the chosen row, the pressed shade, or the busy spinner.
- **A small action applies at once and offers Undo.** A toast says what
  happened ("Figure updated.") with Undo. It rises 4px into the bottom
  centre, stays 6 seconds, waits while the pointer or focus is on it, and
  a new toast replaces the old one. It never asks a question.
- **Saving is quiet.** Nothing shows for a save under `--pause`. A longer
  save shows "Saving" in muted words in the page header, then "Saved" with
  the time. A failed save turns the figure's text red, keeps what was
  typed, and says why beside it.
- **What changed under the person is pointed out once.** A figure filled
  by the agent, restored by Undo or changed by another person gets the
  `--chosen` fill, which fades over `--changed`. Nothing else blinks,
  pulses or counts up.

### What moves, and how

| Thing | Arrives | Leaves |
|---|---|---|
| Menu, dropdown list | Fades in with `--rise` from its trigger, `--enter` | Fades, `--exit` |
| Dialog | The backdrop fades in; the dialog fades in with `--rise`, `--enter` | Fades, `--exit` |
| Hint | Fades, `--enter` | Fades, `--exit` |
| Toast | Fades in with `--rise`, `--enter` | Fades, `--exit` |
| Tab underline | Slides to the new tab, `--slide` | |
| Switch knob | Slides, `--slide` | |
| Spinner | Turns once every 0.8s | |
| A page, a panel, a row, a figure | At once, no movement | At once |

### Never

Bounce, overshoot, scale on hover or press, lift or shadow on hover, a
shimmer on loading bars, staggered rows, numbers that count up, parallax,
decorative spinning icons, confetti, anything that plays on its own.

### Less motion

When the computer asks for less motion, fades and slides stop and things
appear in place. Feedback stays: the hover shade, the focus ring, the
toast, the changed-figure fill (shown for `--changed`, then removed without
a fade) and a spinner that turns slowly, once every 3 seconds.

## Declutter

- **The label is the copy.** No helper text under fields, no captions under
  titles, no small labels above titles. If a label needs explaining, rewrite
  the label.
- **No small print.** No source pages, confidence or timestamps under each
  row. A detail gets its own column or shows when the row is opened.
- **Say each thing once.** A title appears in one place. A status appears
  once per row.
- **No decoration.** No dots, coloured edge lines, emoji, icons beside
  headings, gradients or tinted backgrounds for emphasis. A figure with a
  comment carries a small orange corner mark, as in a spreadsheet. A figure
  the agent was unsure of carries a grey one.
- **Icons only on icon buttons** and the dropdown chevron. Everywhere else,
  words.
- **One primary button per view.** Going somewhere is a link, not a button.

## Wording

Neutral and exact, like a well-kept working paper. No "we", no warmth for
its own sake, British spelling.

- **Name the thing or the action:** "New run", "Fill workbook", "Redo
  statement". A button says what it does, so the person need not reread
  the question.
- **Sentence case.** No exclamation marks, no chatty phrases.
- **An error says what happened and what to do,** in one sentence: "The
  workbook could not be read. Upload it again."
- **An empty state is one sentence and the action:** "No runs yet." with
  "New run".
- **Dates** in the app read "5 Nov 2026". Text copied from the report keeps
  the report's own wording.
- **AI output is as short as the system's own words.** An agent's reason is
  one plain sentence, not a paragraph.
- **One word per thing** on every screen: a "run", a "statement", a
  "note", a "placement", "Review required".

Examples:

| Moment | Words |
|---|---|
| A figure was changed | "Figure updated." with Undo |
| A run failed at a stage | "Cash flows could not be read from pages 14 to 15. Redo statement." |
| The agent was unsure | "Two lines on page 9 could both be other receivables." |
| Nothing to review | "Nothing needs you." |

## Figures

A missing figure shows as a dash, never zero. A nil figure (the report
prints a dash) shows as 0. Negative figures use brackets. A total is never
shown as balanced when it is not.

## How to work

1. Start every UI change as an HTML prototype in `prototypes/`, built from
   these values. The owner approves it before app code changes.
2. Build with the shared parts and tokens only.
3. Check every state in a browser, and run the alignment checks on each.
4. If you change a token or a shared part, update the board and this file in
   the same step.

## What changed from the 30 Nov version

Approved 5 Dec 2026. Each line names the taste principle behind it.

1. **Purpose answers added** (Fit for purpose). The five questions are now
   answered at the top.
2. **Orange has one job** (Every visual device carries meaning). It no
   longer marks the current tab, a switch that is on or a chosen row or
   figure; those move to ink and a new grey, `--chosen #E8EBEE`.
3. **No row and border lines** (owner's call, 1 Dec 2026). Tables, the
   sidebar edge, the tab bar rule and the statement grid's column lines go.
   A statement keeps only its report's total rules.
4. **A smaller system** (A small system, chosen once). Three sizes instead
   of four: 16 goes, and section titles are 14 semibold. Semibold only on
   titles, never on headings inside a statement, totals or card names.
   Four spacing values instead of seven: 4, 12 and 32 go, and each value
   left has one job.
5. **New sections** for who decides, waiting, every state and motion
   (product and motion taste).
6. **Alignment is measured** (Exact in the detail). Named edges, words
   that line up while boxes stick out, hanging brackets on figures, and a
   check script, `docs/alignment-check.js`, run on every screen.
7. **Interaction and motion has its own section** (motion taste). Every
   control's states, hover actions, hints, feedback after an action and
   what moves. The values shrink to five timings and one distance:
   `--fast` merges into `--enter`, `--knob` into `--slide`, `--hint-delay`
   becomes `--pause`, `--hint-leave` goes, and the toast's 8px rise
   becomes the shared 4px `--rise`.
8. **Wording** gains the tone, example lines and the date format (voice
   taste).

Unchanged: the font, the two radii, the control heights, the orange
accent itself and every behaviour rule from 1 Dec.
