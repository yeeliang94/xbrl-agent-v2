import { useEffect, useState, type ReactNode } from "react";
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
      {pageRuns(pages).map(([from, to], i) => (
        <span key={from}>
          {i > 0 && ", "}
          <button type="button" className="pgl" onClick={() => onPage(from)}>
            {from === to ? `Page ${from}` : `Pages ${from}–${to}`}
          </button>
        </span>
      ))}
    </span>
  );
}

/** What the person answered: their own words, else the choice's label. */
const answerText = (q: ScopeQuestion) => q.answer?.text ?? (q.answer?.choice != null ? q.choices[q.answer.choice]?.label : q.answer?.value) ?? "";

/** A working agent shows the spinner beside its name; the others show nothing there. */
function Mark({ block, waiting }: { block: AgentBlock; waiting: boolean }) {
  return block.state === "working" && !waiting ? <Spinner small /> : null;
}

/** The right end of an agent's row: a status where the person must act now, else its time. Only the agent
 * that stopped to ask, while the run waits for the answer, is "Review required"; an agent that finished with
 * points to check shows its time, and its points are in For review. */
function End({ block, waiting, time }: { block: AgentBlock; waiting: boolean; time: ReactNode }) {
  if (block.state === "failed") return <Status kind="failure">Failed</Status>;
  if (waiting && (block.state === "asked" || block.state === "working")) return <Status kind="attention">Review required</Status>;
  if (block.state === "waiting") return <Status kind="neutral">Queued</Status>;
  return <span className="mono ct">{time}</span>;
}

/** A working agent's running time. Only this ticks each second; the rest of the list is left alone, so a
 * long transcript scrolls smoothly while an agent works. */
function Elapsed({ from }: { from: string }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  return <>{clock(from, Date.now())}</>;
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
 * picked agent's steps follow, newest first. The list opens on the agent working now. */
export function ActivityTab({ events, busy, stages, waiting = false, questions = [], onPage }: ActivityTabProps) {
  const [picked, setPicked] = useState<string | null>(null);
  const blocks = agentBlocks(events, busy, stages);

  if (blocks.length === 0) return <div className="empty">No activity.</div>;

  const shown = blocks.find((b) => b.key === picked) ?? [...blocks].reverse().find((b) => b.state === "working") ?? blocks[blocks.length - 1];
  const live = (b: AgentBlock) => b.state === "working";
  const time = (b: AgentBlock) => (b.state === "waiting" || b.name === RUN ? "" : live(b) ? <Elapsed from={b.start} /> : clock(b.start, b.end));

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
            <span className="nm">
              <span>{b.name}</span>
              <Mark block={b} waiting={waiting} />
            </span>
            <End block={b} waiting={waiting} time={time(b)} />
            <span className="sm">{b.summary}</span>
          </button>
        ))}
      </div>
      <div className="steps">
        <h3>{shown.name}</h3>
        {/* Newest first: the step in progress is the first line under the agent's name, so nobody scrolls to
            the bottom to find it (owner, 1 December 2026). */}
        {[...shown.lines].reverse().map((e, i) => {
          const qa = e.kind === "answered" && e.question_id ? questions.find((q) => q.id === e.question_id && q.answer) : undefined;
          const now = live(shown) && !waiting && i === 0;
          const cls = `st${e.kind === "thinking" ? " think" : ""}${now ? " cur" : ""}`;
          return (
            <div key={e.id} className={cls}>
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
