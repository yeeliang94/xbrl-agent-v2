import { useEffect, useState } from "react";
import type { RunEvent, RunStage, ScopeQuestion } from "../../api";
import { Spinner } from "../../components/Spinner";
import { Status } from "../../components/Status";
import { agentBlocks, HIDDEN, pageRuns, RUN, type AgentBlock } from "./activityModel";
import { clock } from "./runModel";

/** The rows a person reads, without the bookkeeping ones (the setup page's reading feed). */
export const activityLines = (events: RunEvent[]) => events.filter((e) => !HIDDEN.has(e.kind));

/** The pages a step looked at, as runs: "Pages 13–15", "Page 19". Each opens its first page. */
function Pages({ pages = [], onPage }: { pages?: number[]; onPage: (page: number) => void }) {
  if (!pages.length) return null;
  return (
    <span className="pgs">
      {pageRuns(pages).map(([from, to]) => (
        <button key={from} type="button" className="pgl" onClick={() => onPage(from)}>
          {from === to ? `Page ${from}` : `Pages ${from}–${to}`}
        </button>
      ))}
    </span>
  );
}

/** What the person answered: their own words, else the choice's label. */
const answerText = (q: ScopeQuestion) => q.answer?.text ?? (q.answer?.choice != null ? q.choices[q.answer.choice]?.label : q.answer?.value) ?? "";

function Mark({ block, waiting }: { block: AgentBlock; waiting: boolean }) {
  if (block.state === "working" && !waiting) return <Spinner small />;
  const kind = block.state === "waiting" ? "waiting" : block.state === "attention" || block.state === "failed" || (block.state === "working" && waiting) ? "attention" : "done";
  return <i className={`am ${kind}`} aria-hidden="true" />;
}

export interface ActivityTabProps {
  events: RunEvent[];
  busy: boolean;
  /** The run's stages: which agents still work. */
  stages?: RunStage[];
  /** Extraction waits for a person's answer: the working agents are marked, not spinning. */
  waiting?: boolean;
  questions?: ScopeQuestion[];
  onPage: (page: number) => void;
}

/** Every agent of the run in one list: its name, its state, its time and one line on where it is. The
 * picked agent's steps follow, oldest first. The list opens on the agent working now. */
export function ActivityTab({ events, busy, stages, waiting = false, questions = [], onPage }: ActivityTabProps) {
  const [picked, setPicked] = useState<string | null>(null);
  const [, setNow] = useState(0);
  const blocks = agentBlocks(events, busy, stages);

  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [busy]);

  if (blocks.length === 0) return <div className="empty">No activity</div>;

  const shown = blocks.find((b) => b.key === picked) ?? [...blocks].reverse().find((b) => b.state === "working") ?? blocks[blocks.length - 1];
  const live = (b: AgentBlock) => b.state === "working";
  const time = (b: AgentBlock) => (b.state === "waiting" || b.name === RUN ? "" : clock(b.start, live(b) ? Date.now() : b.end));

  return (
    <div className="activity">
      <div className="roster" role="list" aria-label="Agents">
        {blocks.map((b) => (
          <button
            key={b.key}
            type="button"
            role="listitem"
            className={b === shown ? "ro on" : "ro"}
            aria-current={b === shown ? "true" : undefined}
            onClick={() => setPicked(b.key)}
          >
            <span className="mk">
              <Mark block={b} waiting={waiting} />
            </span>
            <span className="nm">{b.name}</span>
            <span className="mono ct">{time(b)}</span>
            <span className="sm">{b.state === "failed" ? <Status kind="failure">Failed</Status> : null} {b.summary}</span>
          </button>
        ))}
      </div>
      <div className="steps">
        <h3>{shown.name}</h3>
        {shown.lines.map((e, i) => {
          const qa = e.kind === "answered" && e.question_id ? questions.find((q) => q.id === e.question_id && q.answer) : undefined;
          const now = live(shown) && !waiting && i === shown.lines.length - 1;
          return (
            <div key={e.id} className={now ? "st cur" : "st"}>
              <span className="mono t">{clock(shown.start, e.created_at)}</span>
              {qa ? (
                <span className="qa">
                  <span>{qa.question}</span>
                  <span>{answerText(qa)}</span>
                </span>
              ) : (
                <span className="tx">
                  {e.message} <Pages pages={e.pages} onPage={onPage} />
                </span>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
