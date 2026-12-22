import type { RunEvent, RunStage } from "../../api";

/** Rows that are bookkeeping, not sentences for a person: the loop's step and tool counters, which model
 * started, and whether the code workbench is on. They stay in the run's records and export. */
export const HIDDEN = new Set(["step", "tool", "started", "workbench"]);
/** Rows that say an agent has ended, from the shared agent loop and the notes stage. */
const ENDS = new Set(["finished", "completed", "step_limit", "time_limit", "stopped", "failed"]);

/** A row with no agent name belongs to the stage that wrote it. Rows of setup and of a stage's own
 * bookkeeping (queued, placed) go to the run. */
const SOURCES: Record<string, { name: string; stage?: string }> = {
  reading: { name: "Reading the document", stage: "read" },
  transcription: { name: "Reading the document", stage: "read" },
  extraction: { name: "Figures", stage: "extract" },
  reports: { name: "Reports", stage: "reports" },
  review: { name: "Corrections" },
  fill: { name: "mTool workbook" },
};
/** The stage whose agents write rows with their own name. */
const AGENT_STAGES: Record<string, string> = { extraction: "extract", notes: "notes", reports: "reports" };
export const RUN = "Run";

/** "asked": the agent stopped to ask a person a question. */
export type AgentState = "working" | "waiting" | "done" | "asked" | "failed";

export interface AgentBlock {
  key: string;
  name: string;
  /** The rows a person reads, oldest first. */
  lines: RunEvent[];
  state: AgentState;
  /** One line on where the agent is: its latest step while it works, how it ended once it has. */
  summary: string;
  start: string;
  end: string;
}

/** A page that was read, or found blank: one line each would bury the rest, so they count instead. */
const isPageRead = (e: RunEvent) => e.kind === "page" && /^(Read page|Page \d+ is blank)/.test(e.message);

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** How an agent ended, in a few words: "Done, 2 points to check", "Partly done", "Stopped to ask". */
function ending(lines: RunEvent[]): { state: AgentState; words: string } {
  // The job's own "finished" row comes after the loop's "completed" one and carries the points left open.
  const finished = lines.find((e) => e.kind === "finished");
  if (finished) {
    const open = Number(/(\d+) points?\b/.exec(finished.message)?.[1] ?? 0);
    return { state: "done", words: open ? `Done, ${plural(open, "point")} to check` : "Done" };
  }
  const failed = lines.find((e) => e.kind === "failed");
  if (failed) return { state: "failed", words: failed.message };
  if (lines.some((e) => e.kind === "step_limit" || e.kind === "time_limit")) return { state: "done", words: "Partly done" };
  if (lines.some((e) => e.kind === "completed")) return { state: "done", words: "Done" };
  if (lines.some((e) => e.kind === "asked")) return { state: "asked", words: "Stopped to ask" };
  return { state: "done", words: "Stopped" };
}

/** Reading's progress from its page rows: "Read 23 of 41 pages". */
function reading(all: RunEvent[]): string | null {
  const pages = all.filter(isPageRead);
  if (!pages.length) return null;
  const of = /of (\d+)\./.exec(pages[0].message)?.[1];
  return of ? `Read ${pages.length} of ${of} pages` : `Read ${plural(pages.length, "page")}`;
}

/** The run's activity, one block per agent in the order they started. A stage that starts again after a
 * question reuses its agents' names, so each "session" row opens a new block rather than adding to the
 * stopped one. `stages` says which stages still work; without it, `busy` stands in for every stage. */
export function agentBlocks(events: RunEvent[], busy: boolean, stages?: RunStage[]): AgentBlock[] {
  const groups: { key: string; name: string; source: string; agent: boolean; all: RunEvent[] }[] = [];
  const current = new Map<string, (typeof groups)[number]>();
  // A stage whose agents name their own rows leaves its other rows (queued, its summary) to the run. Runs
  // from before the figures agent named its rows still group by stage.
  const named = new Set(events.filter((e) => e.agent).map((e) => e.source));
  for (const e of events) {
    if (HIDDEN.has(e.kind)) continue;
    const name = e.agent ?? (named.has(e.source) ? RUN : SOURCES[e.source]?.name ?? RUN);
    let group = current.get(name);
    // An agent run starts with a "session" row (notes) or a "statement" row (figures): a restart after a
    // question, a redo or a retry opens a fresh entry instead of joining the one that ended.
    if (!group || (e.agent && (e.kind === "session" || e.kind === "statement"))) {
      group = { key: `${name}-${e.id}`, name, source: e.source, agent: Boolean(e.agent), all: [] };
      current.set(name, group);
      groups.push(group);
    }
    group.all.push(e);
  }
  const stageOf = (name?: string) => (stages ?? []).filter((s) => s.name === name).pop()?.status;
  // Rows with no agent (setup, a stage's queued and summary lines) only show when nothing else does.
  const shown = groups.some((g) => g.name !== RUN) ? groups.filter((g) => g.name !== RUN) : groups;
  return shown.map(({ key, name, source, agent, all }) => {
    const lines = all.filter((e) => !isPageRead(e));
    const last = all[all.length - 1];
    const stage = agent ? AGENT_STAGES[source] : SOURCES[source]?.stage;
    const status = stages ? stageOf(stage) : busy ? "working" : "done";
    const endings = all.filter((e) => ENDS.has(e.kind));
    const ended = endings.length > 0;
    const progress = reading(all);
    let state: AgentState;
    let summary: string;
    if (name === RUN) {
      state = "done";
      summary = last.message;
    } else if (ended) {
      ({ state, words: summary } = ending(all));
    } else if (status === "working" || status === "asking") {
      state = "working";
      summary = progress ?? (lines[lines.length - 1]?.message ?? "");
    } else if (status === "waiting") {
      state = "waiting";
      summary = last.message;
    } else if (status === "failed") {
      state = "failed";
      summary = stages?.filter((s) => s.name === stage).pop()?.error ?? "Failed";
    } else {
      state = "done";
      summary = progress ?? "Done";
    }
    return { key, name, lines: lines.length ? lines : [last], state, summary, start: all[0].created_at,
      // A row written after the agent ended (what its reading showed once compared) is not its working time.
      end: (endings[endings.length - 1] ?? last).created_at };
  });
}

/** Pages as runs: [13, 14, 15, 19] reads as "13–15" and "19". */
export function pageRuns(pages: number[]): [number, number][] {
  const runs: [number, number][] = [];
  for (const p of pages) {
    const run = runs[runs.length - 1];
    if (run && p === run[1] + 1) run[1] = p;
    else runs.push([p, p]);
  }
  return runs;
}
