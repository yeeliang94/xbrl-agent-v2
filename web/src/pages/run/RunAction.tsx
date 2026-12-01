import { api, type Round, type RunDetail } from "../../api";
import { Button } from "../../components/Button";

const newClientId = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;

export interface RunActionProps {
  runId: number;
  run: RunDetail;
  busy: boolean;
  failed: boolean;
  /** A round of corrections the agent is working on now. */
  working: Round | null;
  /** Comments a person wrote that are not yet sent. */
  unsent: number;
  /** Agent answers the server would accept now with Accept all. */
  answered: number;
  acting: boolean;
  act: (work: () => Promise<unknown>) => void;
  onRetry: () => void;
  onFill: () => void;
}

/** The one main action at the top right of the run screen, for where the run is now: Try again after a
 * failure, Stop while an agent works, Send the person's comments, Accept the agent's answers, or Prepare
 * the mTool file once the review is done. */
export function RunAction({ runId, run, busy, failed, working, unsent, answered, acting, act, onRetry, onFill }: RunActionProps) {
  if (failed || run.status === "stopped") {
    return (
      <Button variant="primary" disabled={acting} onClick={onRetry}>
        Try again
      </Button>
    );
  }
  if (run.status === "ready" || run.status === "extracting") {
    return (
      <Button disabled={acting} onClick={() => act(() => api.stopExtraction(runId))}>
        Stop
      </Button>
    );
  }
  if (working) {
    return (
      <Button disabled={acting || working.stop_requested} onClick={() => act(() => api.stopRound(runId, working.id))}>
        Stop
      </Button>
    );
  }
  if (!busy && unsent > 0) {
    const id = newClientId();
    return (
      <Button variant="primary" disabled={acting} onClick={() => act(() => api.sendRound(runId, id))}>
        {`Send ${unsent} comment${unsent === 1 ? "" : "s"}`}
      </Button>
    );
  }
  if (!busy && answered > 0) {
    return (
      <Button variant="primary" disabled={acting} onClick={() => act(() => api.acceptAll(runId))}>
        Accept all
      </Button>
    );
  }
  if (!busy && run.status !== "setup" && run.status !== "reading") {
    return (
      <Button variant="primary" onClick={onFill}>
        Prepare mTool file
      </Button>
    );
  }
  return null;
}
