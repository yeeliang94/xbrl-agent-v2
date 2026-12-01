import type { NeedsYouItem } from "../../api";
import { Icon, IconButton } from "../../components/IconButton";
import { openOptions, reason, type OpenOptions } from "./NeedsYouTab";
import type { NoteView } from "./NoteWork";
import type { Selection } from "./runModel";

/** The items a person walks one by one: everything in For review but an alike group, which is accepted
 * or opened line by line from the list itself. */
export const queueOf = (items: NeedsYouItem[] | undefined) => (items ?? []).filter((i) => i.kind !== "alike");

/** Where the open figure or note sits in the queue, or -1 when it is not in it. */
export function queueIndex(queue: NeedsYouItem[], selection: Selection, note: NoteView | null): number {
  return queue.findIndex((item) => {
    if (note) return (note.kind === "note" && item.note_id === note.id) || (note.kind === "missing" && item.report_id === note.id);
    if (selection?.kind !== "cell" || item.note_id || item.report_id) return false;
    return (
      item.concept_uuid === selection.concept_uuid &&
      (item.period ?? "CY") === selection.period &&
      (item.entity_scope ?? "Company") === selection.entity_scope &&
      (!item.statement || item.statement === selection.statement)
    );
  });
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
