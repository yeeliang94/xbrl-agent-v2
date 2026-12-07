import type { ReactNode } from "react";
import { Icon, IconButton } from "../../components/IconButton";
import { Segmented } from "../../components/Segmented";
import type { LookAction, LookNow, Scope } from "./noteModel";

const SCOPES = [
  { value: "cell" as const, label: "Cell" },
  { value: "row" as const, label: "Row" },
  { value: "column" as const, label: "Column" },
  { value: "table" as const, label: "Table" },
];

export interface NoteToolbarProps {
  now: LookNow;
  tools: { text: boolean; bold: boolean; borders: boolean; top: boolean };
  /** The scope of a table selection; null when a text block or nothing is selected. */
  scope: Scope | null;
  canUndo: boolean;
  /** No change while an agent works. */
  disabled: boolean;
  onScope: (scope: Scope) => void;
  onLook: (action: LookAction) => void;
  onUndo: () => void;
}

/** Undo, then bold, italic, underline, three alignments, indent and borders; Cell, Row, Column or Table for a
 * table. One Tab stop: the browser moves between the buttons with the arrow keys, Home and End (focusgroup,
 * Chrome and Edge). Groups are named and divided, and only the buttons that stay on or off say "pressed". */
export function NoteToolbar({ now, tools, scope, canUndo, disabled, onScope, onLook, onUndo }: NoteToolbarProps) {
  const off = (allowed: boolean) => disabled || !allowed;
  // Why a tool cannot act now, said in its hint (docs/design.md, "Unavailable").
  const waiting = "Wait until the agents finish.";
  const why = (action: LookAction) => {
    if (disabled) return waiting;
    // Bold is off only on a heading, which is bold already.
    if (action.k === "bold" && tools.text) return "A heading is bold already.";
    if (action.k !== "border") return "Click a line or a cell in the note first.";
    if (!tools.borders) return "Click a table cell first.";
    return "The table's first row has no line above it.";
  };
  const b = (label: string, action: LookAction, pressed: boolean | undefined, allowed: boolean, icon: ReactNode, keys?: string) => (
    <IconButton label={label} pressed={pressed} disabled={off(allowed)} why={why(action)} aria-keyshortcuts={keys} onClick={() => onLook(action)}>
      {icon}
    </IconButton>
  );
  const divider = <span className="tb-div" role="separator" aria-orientation="vertical" />;
  return (
    <div className="tb" role="toolbar" aria-label="Format" {...{ focusgroup: "toolbar wrap" }}>
      <IconButton label="Undo" disabled={disabled || !canUndo} why={disabled ? waiting : "Nothing to undo yet."} aria-keyshortcuts="Control+Z Meta+Z" onClick={onUndo}>
        <Icon name="undo" />
      </IconButton>
      {divider}
      <div role="group" aria-label="Style" className="tb-group">
        {b("Bold", { k: "bold" }, now.bold, tools.bold, <b className="glyph">B</b>, "Control+B Meta+B")}
        {b("Italic", { k: "italic" }, now.italic, tools.text, <i className="glyph">I</i>, "Control+I Meta+I")}
        {b("Underline", { k: "underline" }, now.underline, tools.text, <u className="glyph">U</u>, "Control+U Meta+U")}
      </div>
      {divider}
      <div role="group" aria-label="Alignment" className="tb-group">
        {b("Align left", { k: "align", v: "left" }, now.align === "left", tools.text, <Icon name="alignLeft" />)}
        {b("Align centre", { k: "align", v: "center" }, now.align === "center", tools.text, <Icon name="alignCenter" />)}
        {b("Align right", { k: "align", v: "right" }, now.align === "right", tools.text, <Icon name="alignRight" />)}
      </div>
      {divider}
      <div role="group" aria-label="Indent" className="tb-group">
        {b("Decrease indent", { k: "indent", d: -1 }, undefined, tools.text, <Icon name="indentOut" />)}
        {b("Increase indent", { k: "indent", d: 1 }, undefined, tools.text, <Icon name="indentIn" />)}
      </div>
      {divider}
      <div role="group" aria-label="Borders" className="tb-group">
        {b("Top border", { k: "border", v: "top" }, now.top, tools.top, <Icon name="borderTop" />)}
        {b("Bottom border", { k: "border", v: "bottom" }, now.bottom === "single", tools.borders, <Icon name="borderBottom" />)}
        {b("Thick bottom border", { k: "border", v: "thick" }, now.bottom === "double", tools.borders, <Icon name="borderThick" />)}
        {b("No borders", { k: "border", v: "none" }, undefined, tools.borders, <Icon name="borderNone" />)}
      </div>
      {scope && (
        <span className="tb-scope">
          <Segmented label="Select" options={SCOPES} value={scope} onChange={onScope} />
        </span>
      )}
    </div>
  );
}
