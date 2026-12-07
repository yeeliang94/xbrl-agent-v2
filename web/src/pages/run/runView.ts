import type { NoteView } from "./NoteWork";

/** What the run screen shows, as the last part of its address: "SOFP", "SOFP/2" (its second sheet),
 * "checks", "notes/12", "missing/4". Back, Forward and a reload come back to it; a note's template overview
 * is not kept. */
export function viewOf(section: string | null, note: NoteView | null, sheet = 0): string | null {
  if (section === null) return null;
  if (section === "notes") return note?.kind === "note" ? `notes/${note.id}` : note?.kind === "missing" ? `missing/${note.id}` : null;
  return sheet > 0 ? `${section}/${sheet + 1}` : section;
}

/** The section and its sheet (counted from 0), or the note, an address names. */
export function readView(view: string): { section: string; sheet: number } | { note: NoteView } | null {
  const [kind, id] = view.split("/");
  if ((kind === "notes" || kind === "missing") && /^\d+$/.test(id ?? "")) return { note: { kind: kind === "notes" ? "note" : "missing", id: Number(id) } };
  return kind ? { section: kind, sheet: /^\d+$/.test(id ?? "") ? Math.max(Number(id) - 1, 0) : 0 } : null;
}

