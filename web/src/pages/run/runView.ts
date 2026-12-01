import type { NoteView } from "./NoteWork";

/** What the run screen shows, as the last part of its address: "SOFP", "checks", "notes/12", "missing/4".
 * Back, Forward and a reload come back to it; a note's template overview is not kept. */
export function viewOf(section: string | null, note: NoteView | null): string | null {
  if (section === null) return null;
  if (section === "notes") return note?.kind === "note" ? `notes/${note.id}` : note?.kind === "missing" ? `missing/${note.id}` : null;
  return section;
}

/** The section, or the note, an address names. */
export function readView(view: string): { section: string } | { note: NoteView } | null {
  const [kind, id] = view.split("/");
  if ((kind === "notes" || kind === "missing") && /^\d+$/.test(id ?? "")) return { note: { kind: kind === "notes" ? "note" : "missing", id: Number(id) } };
  return kind ? { section: kind } : null;
}

/** The browser tab's name: the screen first, then the run, then the app, so several tabs can be told apart. */
export const titleOf = (screen: string, run: string) => [screen, run, "XBRL Agent"].filter(Boolean).join(" · ");
