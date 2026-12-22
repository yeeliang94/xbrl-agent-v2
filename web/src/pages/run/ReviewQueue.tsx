import type { FigurePlace, NeedsYouItem } from "../../api";
import { Icon, IconButton } from "../../components/IconButton";
import { openOptions, reason, type OpenOptions } from "./NeedsYouTab";
import type { NoteView } from "./NoteWork";
import type { Selection } from "./runModel";

/** The items a person walks one by one: everything in For review, with an alike group walked line by line,
 * as the list opens it. Its length is the count on the For review tab, so the tab and "3 of 24" agree. */
export const queueOf = (items: NeedsYouItem[] | undefined): NeedsYouItem[] =>
  (items ?? []).flatMap((i) =>
    i.kind === "alike"
      ? (i.lines ?? []).map((line) => ({ ...line, kind: "alike" as const, title: line.printed_label, message: i.message, count: i.count ?? i.lines?.length }))
      : [i],
  );

/** The fields that tell one item from another across reloads of the list. */
const itemKey = (i: FigurePlace & { kind?: string; title?: string }) =>
  [i.kind, i.title, i.statement, i.concept_uuid, i.period, i.entity_scope, i.note_id, i.report_id, i.field_id].map((v) => v ?? "").join("|");

/** Where the open figure or note sits in the queue, or -1 when it is not in it. A note or figure can be in
 * the list more than once (a note to check that also has a gap in its source): the item the person opened
 * is the one meant, so Next moves on from it. */
export function queueIndex(queue: NeedsYouItem[], selection: Selection, note: NoteView | null, opened: FigurePlace | null = null): number {
  const matches = (item: NeedsYouItem) => {
    if (note) return (note.kind === "note" && item.note_id === note.id) || (note.kind === "missing" && item.report_id === note.id);
    if (selection?.kind !== "cell" || item.note_id || item.report_id) return false;
    return (
      item.concept_uuid === selection.concept_uuid &&
      ((item.period ?? "CY") === selection.period || (selection.figure_id != null && item.figure_ids?.includes(selection.figure_id) === true)) &&
      (item.entity_scope ?? "Company") === selection.entity_scope &&
      (!item.statement || item.statement === selection.statement)
    );
  };
  const mine = opened ? queue.findIndex((item) => itemKey(item) === itemKey(opened) && matches(item)) : -1;
  return mine >= 0 ? mine : queue.findIndex(matches);
}

/** Above the figure or note opened from For review: why it is there, where it sits in the list, and the
 * way to the one before or after it, so a reviewer walks the list without going back to it. */
export function ReviewQueue({ queue, at, onOpen }: { queue: NeedsYouItem[]; at: number; onOpen: (item: NeedsYouItem, options: OpenOptions) => void }) {
  const item = queue[at];
  if (!item) return null;
  const go = (to: number) => {
    const next = queue[to];
    if (next) onOpen(next, openOptions(next));
  };
  return (
    <div className="queue">
      <span className="queue-why">{reason(item)}</span>
      <span className="meta mono">{`${at + 1} of ${queue.length}`}</span>
      <IconButton label="Previous for review" disabled={at === 0} onClick={() => go(at - 1)}>
        <Icon name="previous" />
      </IconButton>
      <IconButton label="Next for review" disabled={at === queue.length - 1} onClick={() => go(at + 1)}>
        <Icon name="next" />
      </IconButton>
    </div>
  );
}
