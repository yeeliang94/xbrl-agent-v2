import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { slideRows } from "../../swap";
import { Skeleton } from "../../components/Skeleton";
import { Hint, hintFor } from "../../components/Hint";
import { errorMessage, type AlikeLine, type FigurePlace, type NeedsYou, type NeedsYouItem } from "../../api";
import { Button } from "../../components/Button";
import { Status } from "../../components/Status";

/** The reason each kind of item waits for a person. */
export function reason(item: NeedsYouItem): string {
  switch (item.kind) {
    case "failed_check":
      return "Failed";
    case "unsure":
      return "Unsure";
    case "agent_comment":
      return "Agent comment";
    case "alike":
      return `${item.count ?? item.lines?.length ?? 0} alike`;
    case "note_to_check":
      return "Check note";
    case "unplaced_note":
      return "Not placed";
    case "note_gap":
      return "Gap in source";
    case "missing_field":
      return "Missing field";
    case "note_too_long":
      return "Too long for mTool";
  }
}

/** How an item opens. A failed check's explanation (`failure`) goes with it to the Source tab; other
 * figures say theirs there already (an unsure figure's reason, an agent's comment on it). `stay` keeps this
 * list in view, for the arrow keys. `comment` shows the Comments tab with that comment first, for an agent's
 * comment on the notes as a whole, which no note's panel shows: the Comments tab lists it with a Done button. */
export interface OpenOptions {
  failure?: string;
  stay?: boolean;
  comment?: number;
}

/** What to carry when an item opens. */
export function openOptions(item: NeedsYouItem, stay = false): OpenOptions {
  return {
    failure: item.kind === "failed_check" ? item.message : undefined,
    comment: item.kind === "agent_comment" && item.statement === "NOTES" && !item.note_id && !item.report_id ? item.comment_id ?? undefined : undefined,
    stay,
  };
}

export interface NeedsYouTabProps {
  needs: NeedsYou | null;
  extracting: boolean;
  busy: boolean;
  /** Opens the item's figure. */
  onOpen: (place: FigurePlace, options?: OpenOptions) => void;
  /** Accepts the alike lines on screen. */
  onAcceptAlike: (lines: AlikeLine[]) => Promise<void>;
  /** Escape: nothing selected. */
  onClear?: () => void;
  /** Some items are shown elsewhere on screen (the failed checks, on the Checks page). */
  others?: boolean;
}

/** The lines filed under another name, each beside its field, so what Accept all accepts is always in view. Why
 * the agent chose the field shows on hover or keyboard focus. */
function Alike({ item, busy, onOpen, onAccept }: { item: NeedsYouItem; busy: boolean; onOpen: NeedsYouTabProps["onOpen"]; onAccept: NeedsYouTabProps["onAcceptAlike"] }) {
  const hints = useId();
  const lines = item.lines ?? [];
  const [error, setError] = useState("");
  const [accepting, setAccepting] = useState(false);
  async function accept() {
    setError("");
    setAccepting(true);
    try {
      await onAccept(lines);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setAccepting(false);
    }
  }
  return (
    <div className="nyi">
      <div className="dh">
        <span className="nyi-title">{item.title}</span>
        <Status kind="neutral">{reason(item)}</Status>
      </div>
      <div className="alike">
        <div className="alike-head">
          <span>Line in report</span>
          <span>Filed as</span>
        </div>
        {lines.map((line, i) => (
          <div key={line.figure_id}>
            <button type="button" className="alike-line" onClick={() => onOpen(line)} {...(line.reason ? hintFor(`${hints}-${i}`) : {})}>
              <span>{line.printed_label}</span>
              <span>{line.field_label}</span>
            </button>
            {line.reason && (
              <Hint id={`${hints}-${i}`} kind="card">
                <span>{line.reason}</span>
              </Hint>
            )}
          </div>
        ))}
      </div>
      <div className="bar">
        {error && (
          <span className="error" role="alert">
            {error}
          </span>
        )}
        <span className="spacer" />
        {!busy && (
          <Button disabled={accepting} onClick={accept}>
            Accept all
          </Button>
        )}
      </div>
    </div>
  );
}

/** Keys that follow each item, not its position, so focus stays on it when the list around it changes.
 * Two items alike in every field are told apart by how many came before. */
function itemKeys(items: NeedsYouItem[]): string[] {
  const seen = new Map<string, number>();
  return items.map((item) => {
    const key = [item.kind, item.title, item.check, item.comment_id, item.concept_uuid, item.period, item.entity_scope, item.note_id, item.report_id].map((v) => v ?? "").join("|");
    const n = seen.get(key) ?? 0;
    seen.set(key, n + 1);
    return n ? `${key}#${n}` : key;
  });
}

/** Everything that waits for a person, in the server's order: one line each. */
export function NeedsYouTab({ needs: latest, extracting, busy, onOpen, onAcceptAlike, onClear, others = false }: NeedsYouTabProps) {
  const hints = useId();
  // The list on screen follows the newest one a step behind: when a row has left, the rest slide up.
  const list = useRef<HTMLDivElement>(null);
  const [needs, setNeeds] = useState(latest);
  useEffect(() => {
    if (latest === needs) return;
    const next = new Set(latest ? itemKeys(latest.items) : []);
    const left = needs !== null && latest !== null && itemKeys(needs.items).some((key) => !next.has(key));
    if (left) slideRows(list.current, () => setNeeds(latest));
    else setNeeds(latest);
  }, [latest]);
  if (extracting) return <div className="empty">Shown when the agents finish.</div>;
  if (!needs) return <Skeleton label="Loading items for review" />;
  const keys = itemKeys(needs.items);
  // From an item, the arrow keys move to the next or previous one and open its figure, keeping this list
  // in view; Escape clears the selection. Keys pressed inside an alike group stay with that group.
  function step(event: KeyboardEvent<HTMLDivElement>) {
    if (!needs) return;
    const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>("button.nyi")];
    const at = buttons.indexOf(event.target as HTMLButtonElement);
    if (at < 0) return;
    if (event.key === "Escape" && onClear) {
      event.preventDefault();
      onClear();
      return;
    }
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const next = buttons[event.key === "ArrowDown" ? Math.min(buttons.length - 1, at + 1) : Math.max(0, at - 1)];
    const item = next && needs.items[Number(next.dataset.i)];
    if (!next || !item) return;
    event.preventDefault();
    next.focus();
    onOpen(item, openOptions(item, true));
  }
  return (
    <div className="nyl" ref={list} onKeyDown={step}>
      {needs.items.length === 0 && <div className="empty">{others ? "Nothing else to review." : "Nothing to review."}</div>}
      {needs.items.map((item, index) =>
        item.kind === "alike" ? (
          <Alike key={`alike-${index}`} item={item} busy={busy} onOpen={onOpen} onAccept={onAcceptAlike} />
        ) : (
          <div key={keys[index]} className="nyi-wrap">
            {/* Why it needs a look shows on hover or keyboard focus, in place of a title box. */}
            <button type="button" className="nyi" data-i={index} onClick={() => onOpen(item, openOptions(item))} {...(item.message ? hintFor(`${hints}-${index}`) : {})}>
              <span className="dh">
                <span className="nyi-title">{item.title}</span>
                <Status kind={item.kind === "note_too_long" || item.kind === "failed_check" ? "failure" : "neutral"}>{reason(item)}</Status>
              </span>
            </button>
            {item.message && (
              <Hint id={`${hints}-${index}`} kind="card">
                <span>{item.message}</span>
              </Hint>
            )}
          </div>
        ),
      )}
    </div>
  );
}

