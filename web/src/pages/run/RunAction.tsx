import { useState } from "react";
import { api, type Round, type RunDetail } from "../../api";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";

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
 * failure, Stop while an agent works, Send the person's comments, Accept the agent's answers, or Fill
 * the mTool workbook once the review is done. */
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
      <StopButton
        disabled={acting}
        title="Stop the run?"
        sentence="The agents stop now. The figures saved so far are kept, and Try again starts them again."
        confirm="Stop run"
        onStop={() => act(() => api.stopExtraction(runId))}
      />
    );
  }
  if (working) {
    return (
      <StopButton
        disabled={acting || working.stop_requested}
        why={working.stop_requested ? "The agent is stopping." : undefined}
        title="Stop the corrections?"
        sentence="The agent stops now. The changes it made so far are kept."
        confirm="Stop corrections"
        onStop={() => act(() => api.stopRound(runId, working.id))}
      />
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
        Fill mTool workbook
      </Button>
    );
  }
  return null;
}

/** Stop asks first: it ends an agent's work mid-way, which cannot be taken back (docs/design.md, "Undo for
 * small things, ask for big ones"). The dialog's button names the action. */
function StopButton({ disabled, why, title, sentence, confirm, onStop }: { disabled: boolean; why?: string; title: string; sentence: string; confirm: string; onStop: () => void }) {
  const [asking, setAsking] = useState(false);
  return (
    <>
      <Button disabled={disabled} why={why} onClick={() => setAsking(true)}>
        Stop
      </Button>
      <Dialog
        open={asking}
        title={title}
        onClose={() => setAsking(false)}
        actions={
          <>
            <Button variant="quiet" onClick={() => setAsking(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              onClick={() => {
                setAsking(false);
                onStop();
              }}
            >
              {confirm}
            </Button>
          </>
        }
      >
        <p>{sentence}</p>
      </Dialog>
    </>
  );
}
