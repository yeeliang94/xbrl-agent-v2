# design.md — how the browser app looks

Read this before you design or change any screen in `web/`.

**Status: the owner approved this direction on 30 November 2026.** The app
uses it: `web/src/styles/tokens.css` and the shared parts in
`web/src/components/` hold these values, as drawn in
`prototypes/new-look-prototype.html`.

The visual reference is the "XBRL Agent design system" board in Claude
Design: https://claude.ai/artifact/XxMKnmx9ywuCzpVtwPmaqw. It has four
pages: foundations, shared parts, rules and an example screen.

## The feel

Clean, light and quiet, like a well-set financial report. The tool is for
accountants checking figures, so the figures stand out and everything else
steps back. Orange is used sparingly, as a single brand accent. Every
element must earn its place. When in doubt, take it out.

## Foundations

Every value is a CSS variable in `tokens.css`. Never type a hex, pixel size
or font into a component. The values below are the whole set. Adding one
needs the owner's agreement.

### Colour

| Job | Value |
|---|---|
| Page | `#F4F5F7` |
| Panel and sidebar | `#FFFFFF` |
| Line | `#E4E7EA` |
| Control border | `#D0D5DA` |
| Secondary text | `#5F6B76` |
| Empty line, sheet labels | `#8D969F` |
| Text | `#1F2328` |
| Accent | `#D04A02` |
| Accent hover | `#B84102` |
| Accent text | `#A83B00` |
| Accent tint | `#FDF1EA` |
| Error text | `#B42318` |
| Error tint | `#FDECEA` |

- **No black surfaces.** The sidebar is white with a line on its right edge.
  The darkest thing on a screen is the text.
- **Orange in four places only:** the one primary button, the current tab's
  underline, a switch that is on, and a "Review required" status. Nothing
  else is orange. A screen with several orange things is wrong.
- **Red is for errors only.** No green and no amber.

### Type

The font is the computer's own: Segoe UI on Windows, Helvetica Neue on a
Mac, Arial as the fallback. Nothing is downloaded.

`font-family: "Segoe UI", "Helvetica Neue", Helvetica, Arial, sans-serif`

There are four sizes and no others:

| Size / line height | Weight | Use |
|---|---|---|
| 20 / 28 | Semibold 600 | Page title, one per page |
| 16 / 24 | Semibold 600 | Section and dialog titles |
| 14 / 22 | Regular 400 | Everything else |
| 12 / 16 | Regular 400 | Status labels and table footnotes only |

Semibold is for titles only. Body text, buttons and table headers are
regular. Figures use the same font with tabular numbers, so digits line up
in columns.

### Spacing

Use one scale: 4, 8, 12, 16, 24, 32, 48.

- 24 inside every panel and dialog, on all four sides.
- 24 between panels. 32 between the page edge and its content.
- 16 between rows inside a panel.
- 12 between a paragraph and the next one, and between buttons in a row.
- 8 between an icon and its word.

Give content room. If a screen looks cramped, remove something. Do not shrink
the gaps.

### Corners

There are two radii and no others:

- **6** for controls: buttons, fields, dropdowns, menu items, status labels
  and toasts.
- **10** for containers: panels, dialogs and menus.

No pills. The only round shapes are the switch and its knob.

### Heights

- 36 for every control: buttons, fields, dropdowns, menu items and sidebar
  items.
- 28 for the compact button and the icon button. Use them only inside a
  table row, a toolbar or a card. Never put one beside a 36 control.
- 44 for a table row. 36 for a table header.
- 64 for the page header and the sidebar's top row, so the page title and
  the app's name sit on one line.
- 24 for a status label.

### Depth

Flat. Panels have no border and no shadow. A thing that floats above the
page (menu, dialog) has a line border and one soft shadow:
`0 4px 16px rgba(31, 35, 40, 0.08)`.

## Shared parts

Use one part per job. Reuse a part before you add one. The shapes and
behaviour follow the conventions of widely used libraries (Radix, shadcn/ui,
Fluent and Carbon), so they feel familiar. We borrow the patterns only. No
library is installed.

| Job | Part | Pattern |
|---|---|---|
| Any action | `Button` | Primary (orange fill, one per view), secondary (white, grey border), quiet (text only). Normal and compact. |
| Icon-only action | `IconButton` | 28 square, with an `aria-label`. Its name shows in a `Hint`. When it cannot act it is marked unavailable (`aria-disabled`), never switched off, so focus stays on it. Only a button that stays on or off says "pressed". |
| A name or a reason on hover | `Hint` | A dark label under an icon button, or a white card behind a mark (a figure's doubt or comment, a review item's reason). Opens on hover after a pause, at once on keyboard focus, closes on Escape; the pointer can rest on it. Never the only place a fact is shown. |
| On or off | `Switch` | Orange when on |
| Views of one thing | `Tabs` | Words on a line over a thin rule. The current tab has a 2px orange underline. Used for Settings sections and the run side panel. |
| Pick one of a few | `Segmented` | Joined buttons in one grey border. The chosen one has the page grey fill. |
| Pick from a list | `Select` | The browser's own select in the app's look (Chrome and Edge customizable select): a bordered box with a chevron, as wide as its longest choice, opening a list in the `Menu` look with a tick on the chosen item (prototypes/dropdown-prototype.html). Never the computer's own menu. |
| A list of choices | `Menu` | White, radius 10. Items are 36 high with radius 6. Hover is the page grey. |
| Type text | `TextInput`, `TextArea` | White, grey border. An error turns the border red. |
| A state | `Status` | A small label with a word in it. No dot. |
| A container | `Panel` | White, radius 10, padding 24 |
| Rows of records | `Table` | Thin lines between rows and no column lines |
| A question that blocks | `Dialog` | The browser's own dialog (`showModal`): title, one sentence, buttons on the right. Escape or a click outside closes it. |
| A failure | `Failure` | A red-tint box with the server's sentence |
| Nothing to show | Empty state | One short sentence on the page grey |
| A quiet confirmation | `Toast` | Dark grey, radius 6. In the top layer; waits for a dialog to close; stays while the pointer rests on it. |

### Status

A status is a word in a small label. It is grey for every normal state
(Queued, In progress, Complete). It is orange tint for "Review required" and
red tint for "Failed". Colour appears only when the reader has to act.

## Behaviour

Owner approved on 1 December 2026, from `prototypes/review-workspace-prototype.html` and
`prototypes/fluid-prototype.html`, following Google's Modern Web Guidance.

- **Chrome and Edge only**, version 151 or later. Their newest features are used directly, with no
  fallbacks for other browsers and no polyfill packages.
- **Overlays use the browser's top layer.** A dialog is a `<dialog>` opened with `showModal()`. A list,
  hint or toast is a popover. No z-index values for them and no portals to the end of the page.
- **Motion has few values:** `--enter` 0.15s with `--ease`, `--exit` 0.1s, `--rise` 4px, `--slide` 0.2s for
  the tab underline. Only opacity and a small rise move. Nothing animates width, height, top or left, and a
  figure never animates.
- **Less motion removes movement, not feedback.** Fades are dropped with everything else, but a spinner
  still turns, slowly.
- **Every state survives Windows high contrast.** Focus, the open tab, the chosen row and figure, a switch
  that is on and a status each have a forced-colors rule. Underlines and dividers are borders, never
  shadows or fills.
- **A highlight box fills its row.** The box round a figure, its hover box and its edit field always take
  the row's real height, including a row whose name wraps onto two lines.
- **A scroll area with sticky parts reserves room for them** (`scroll-padding`), keeps sideways swipes in
  itself (`overscroll-behavior`) and keeps room for its scroll bar (`scrollbar-gutter`). The scroll bar's
  thumb is `--faint`, about 3 to 1 on white.
- **A toolbar is one Tab stop.** The arrow keys move inside it (`focusgroup`). So do tab bars.
- **Keyboard work is never thrown away.** A change shows at once and saves behind it; a change made
  while one saves waits its turn.
- **Ids come from the part**, so two parts on one screen never share one.
- **The address and the browser tab name what is on screen,** so Back, Forward and a reload return to it.

## Alignment

Most screens that look untidy have an alignment fault. Check these on every
screen:

- **One left edge.** The page title, the panel's content and the table's
  first column start on shared lines. Text in a table cell lines up with the
  text in its header.
- **Centred on the row.** Everything in a row is centred vertically: the
  label, control, status and button. Set this on the row itself
  (`align-items: center`), never with a nudge on one item.
- **One label column.** On a page (Settings, setup), a form puts each label
  on the left and its control in one right-hand column, so every control
  starts at the same point and is the same width. The form's button sits at
  the bottom right. In a dialog or the login card, which are narrow, the
  label sits above its control instead.
- **Same heights.** Controls side by side are all 36 high, so their text
  sits on one line.
- **Numbers right, words left.** Figures and their headers are
  right-aligned. Everything else is left-aligned. Nothing is centred in a
  table.
- **Buttons at the right.** In a dialog or form the buttons sit at the
  bottom right, with the primary button last.
- **Equal gaps.** Siblings have the same gap, set on the parent with `gap`.
  Never use margins on single items.
- **Shared top line.** Side-by-side panels start at the same height, with
  their titles on one line.
- **No one-off values.** If a position needs a number that is not on the
  spacing scale, the layout is wrong. Fix the layout.

## Declutter

- **The label is the copy.** No helper text under fields, no captions under
  titles, and no small labels above titles. If a label needs explaining,
  rewrite the label.
- **No small print.** Do not put source pages, confidence scores or
  timestamps under each row. Put a detail in its own column, or show it when
  the user opens the row.
- **Say each thing once.** A title appears in one place only. A status
  appears once per row.
- **No decoration.** No dots, coloured edge lines, emoji, icons beside
  headings or tinted backgrounds for emphasis. A figure with a comment
  carries a small orange corner mark, as in a spreadsheet. A figure the
  agent was unsure of carries a grey one.
- **Icons only on icon buttons** and on the dropdown chevron.
- **One primary button per view.**

## Wording

Use professional business language. Be plain, complete and calm.

- Name the thing or the action: "New run", "Export", "Review required".
- Use sentence case, with no exclamation marks and no chatty phrases.
- An error says what happened and what to do, in one sentence: "The
  workbook could not be read. Upload it again."
- An empty state is one short sentence: "No runs yet."
- Use the same word for the same thing on every screen.

## Figures

A missing figure shows as a dash, never zero. A nil figure (the report
prints a dash) shows as 0. Negative figures use
brackets. A total is never shown as balanced when it is not.

## How to work

1. Start every UI change as an HTML prototype in `prototypes/`, built from
   these values. The owner approves it before any app code changes.
2. Build with the shared parts and tokens only.
3. Check every state in a browser: each page, dropdown, menu, dialog, empty
   state and error state. Check the alignment list above on each one.
4. If you change a token or a shared part, update the board and this file in
   the same step.
