import { useEffect, useState } from "react";
import type { RunDetail, RunEvent, RunStage } from "../../api";
import { Status } from "../../components/Status";
import { RUN_STATUS } from "../runStatus";
import { agentBlocks } from "./activityModel";
import { clock, isBusy } from "./runModel";

/** The stages whose agents fill the run, as a person names them. */
const AGENTS: Record<string, string> = { extract: "The figures agent", notes: "The notes agent", reports: "The reports agent" };

/** Each agent stage's latest row: a retry adds a new row for the same stage. */
function latest(stages: RunStage[]): RunStage[] {
  const by = new Map<string, RunStage>();
  for (const s of stages) if (AGENTS[s.name]) by.set(s.name, s);
  return [...by.values()];
}

/** The run's state in one line beside its name, in the runs list's words (`RUN_STATUS`), so one run reads
 * the same on both screens: working with how many agents and for how long, waiting for a person, failed or
 * stopped with which agent, or in review with how long its agents ran. The server keeps the run
 * "extracting" while the notes or reports agent works; the stages say which agent stopped. */
export function RunState({ run, events, asking }: { run: RunDetail; events: RunEvent[]; asking: boolean }) {
  const running = isBusy(run);
  const [, setNow] = useState(0);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);

  const stages = latest(run.stages ?? []);
  // The time of the current work: from the earliest start among the agent stages' latest rows, so a redo
  // or a retry days later does not count the days between.
  const starts = stages.map((s) => s.started_at).filter((t): t is string => t !== null).sort();
  const ends = stages.map((s) => s.finished_at).filter((t): t is string => t !== null).sort();
  const since = starts[0];
  const ended = stages.find((s) => s.status === "failed") ?? stages.find((s) => s.status === "stopped");

  const word = RUN_STATUS[run.status] ?? { label: run.status, kind: "neutral" as const };
  if (asking) return <Status kind="attention">{RUN_STATUS.needs_answer.label}</Status>;
  if (running) {
    const agents = agentBlocks(events, true, run.stages).filter((b) => b.state === "working").length;
    return (
      <span className="run-state">
        <Status kind="working">{word.label}</Status>
        <span className="meta">
          {agents > 0 ? `${agents} ${agents === 1 ? "agent" : "agents"} working` : "Starting"}
          {since && <span className="mono">{` · ${clock(since, Date.now())}`}</span>}
        </span>
      </span>
    );
  }
  if (run.status === "failed" || ended) {
    const failed = run.status === "failed" || ended?.status === "failed";
    return (
      <span className="run-state">
        {failed ? <Status kind="failure">Failed</Status> : <Status kind="neutral">Stopped</Status>}
        {ended && <span className="meta">{`${AGENTS[ended.name]} ${failed ? "failed" : "was stopped"}`}</span>}
      </span>
    );
  }
  if (run.status === "stopped") return <Status kind="neutral">{word.label}</Status>;
  // In review is the run's resting state, and the For review tab already says what needs a look: only the
  // run time shows. Filed keeps its word.
  return (
    <span className="run-state">
      {run.status !== "in_review" && <Status kind={word.kind}>{word.label}</Status>}
      {since && ends.length > 0 && (
        <span className="meta">
          {"Run time "}
          <span className="mono">{clock(since, ends[ends.length - 1])}</span>
        </span>
      )}
    </span>
  );
}
