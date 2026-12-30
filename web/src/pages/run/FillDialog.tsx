import { useEffect, useRef, useState } from "react";
import { api, errorMessage, type Fill, type StartingWorkbook } from "../../api";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Count } from "../../components/Count";
import { Status } from "../../components/Status";
import { PlacementsCheck } from "./PlacementsCheck";
import { POLL_MS } from "./useRunData";

/** The longest wait between two asks after failed ones. */
export const MAX_POLL_MS = 10000;

interface Line {
  id: string;
  name: string;
  reason: string;
}

const TEMPLATE_WORDS: Record<string, string> = {
  unknown: "Template not recognised",
  probably_compatible: "Template not on the known list",
};

const active = (fill: Fill | null) => fill !== null && (fill.job_status === "queued" || fill.job_status === "filling");
/** The fill is ready but its places are still being looked for (step 12). */
const looking = (fill: Fill | null) => fill?.job_status === "ready" && (fill.investigation === "queued" || fill.investigation === "working");
/** A search for places takes minutes, so it is asked after less often than a fill. */
const LOOKING_POLL_MS = 3000;

/**
 * "Fill mTool workbook": choose the run's mTool template and fill a copy of it. While it fills the
 * dialog waits; once ready it becomes the receipt, with the counts, each reason a line was not written and
 * Download. Opened again, it picks up a fill still running, or shows the latest ready fill's receipt,
 * from which another template can be chosen. A run with a starting workbook fills that workbook, so
 * nothing is chosen (step 10g).
 */
export function FillDialog({ runId, open, waiting: forReview = 0, empty = 0, onClose }: { runId: number; open: boolean; waiting?: number | null; empty?: number | null; onClose: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [fill, setFill] = useState<Fill | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [misses, setMisses] = useState(0);
  const [checking, setChecking] = useState(false);
  // undefined while asking: null for a run filled from a template, else the workbook attached at setup.
  const [starting, setStarting] = useState<StartingWorkbook | null | undefined>(undefined);
  const input = useRef<HTMLInputElement>(null);

  // On open: the fill still running, or the latest ready one with its receipt; otherwise start fresh.
  useEffect(() => {
    if (!open) return;
    let gone = false;
    setFile(null);
    setFill(null);
    setError("");
    setMisses(0);
    setChecking(false);
    setStarting(undefined);
    // Until the server says whether the run has a starting workbook, nothing is offered to fill.
    api.startingWorkbook(runId).then(
      (book) => !gone && setStarting(book),
      (failure) => !gone && setError(errorMessage(failure)),
    );
    api
      .fills(runId)
      .then(async (fills) => {
        const last = fills[fills.length - 1] ?? null;
        if (gone || last === null) return;
        if (active(last)) setFill(last);
        else if (last.job_status === "ready") {
          const full = await api.fill(runId, last.id);
          if (!gone) setFill(full);
        }
      })
      .catch(() => undefined);
    return () => {
      gone = true;
    };
  }, [open, runId]);

  // Ask for the fill until it is ready or failed. A failed ask is shown and asked again, waiting longer each time.
  const fillId = fill?.id;
  const waiting = open && (active(fill) || looking(fill));
  useEffect(() => {
    if (!waiting || fillId === undefined) return;
    let gone = false;
    const timer = setTimeout(async () => {
      try {
        const next = await api.fill(runId, fillId);
        if (gone) return;
        setError("");
        setMisses(0);
        setFill(next);
      } catch (failure) {
        if (gone) return;
        setError(errorMessage(failure));
        setMisses((n) => n + 1);
      }
    }, Math.min((looking(fill) ? LOOKING_POLL_MS : POLL_MS) * 2 ** misses, MAX_POLL_MS));
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [waiting, fillId, fill, runId, misses]);

  async function start() {
    if (!file && !starting) return;
    setSending(true);
    setError("");
    setMisses(0);
    try {
      setFill(await api.startFill(runId, starting ? null : file));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setSending(false);
    }
  }

  async function download() {
    if (!fill) return;
    setSending(true);
    setError("");
    try {
      if (!fill.stale) {
        const latest = await api.fill(runId, fill.id);
        if (latest.stale) {
          setFill(latest);
          return;
        }
      }
      await api.downloadFill(runId, fill);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setSending(false);
    }
  }

  function choose(next: File | undefined) {
    if (next) {
      setFile(next);
      setFill(null);
      setError("");
    }
    if (input.current) input.current.value = "";
  }

  const errorLine = error && (
    <p className="error" role="alert">
      {error}
    </p>
  );
  // What a person has not settled yet: a workbook can be filled as a draft, but never without saying so.
  const left = (forReview !== 0 || empty !== 0) && (
    <dl className="fill-counts">
      {forReview !== 0 && (
        <>
          <dt>For review</dt>
          <dd>{forReview === null ? "Loading" : <Count value={forReview} attention />}</dd>
        </>
      )}
      {empty !== 0 && (
        <>
          <dt>Required fields left empty</dt>
          <dd>
            {empty === null ? "Loading" : <Count value={empty} attention />}
          </dd>
        </>
      )}
    </dl>
  );
  const picker = (
    <input ref={input} type="file" hidden accept=".xlsx,.xlsm" aria-label="mTool template" onChange={(e) => choose(e.target.files?.[0])} />
  );

  if (checking && fill) {
    const back = (next: Fill) => {
      setChecking(false);
      setMisses(0);
      setFill(next);
    };
    return <PlacementsCheck runId={runId} fill={fill} open={open} onCancel={() => setChecking(false)} onFilled={back} />;
  }

  if (fill?.job_status === "ready" && fill.receipt) {
    const { counts, template } = fill.receipt;
    const compatibility = template.compatibility ?? "known";
    const stale = Boolean(fill.stale);
    const check = fill.status === "needs review" || compatibility !== "known";
    const templateWords = TEMPLATE_WORDS[compatibility] ?? "Check the template";
    const toCheck = fill.investigation === "done" && (fill.placements_open ?? 0) > 0;
    const lines: Line[] = [
      ...template.reasons.map((reason, i) => ({ id: `template|${i}`, name: reason, reason: templateWords })),
      ...fill.receipt.lines,
    ];
    // Each reason is said once, with the lines it covers folded under it.
    const byReason = new Map<string, Line[]>();
    for (const line of lines) byReason.set(line.reason, [...(byReason.get(line.reason) ?? []), line]);
    const groups = [...byReason];
    const title = stale ? "mTool workbook is out of date" : check ? "mTool workbook needs a check" : "mTool workbook filled";
    return (
      <Dialog
        open={open}
        title={title}
        onClose={onClose}
        actions={
          <>
            <Button variant="quiet" onClick={onClose}>
              Close
            </Button>
            <Button variant={toCheck || stale ? "outline" : "primary"} disabled={sending} onClick={download}>
              Download
            </Button>
            {toCheck && (
              <Button variant={stale ? "outline" : "primary"} onClick={() => setChecking(true)}>
                Check placements
              </Button>
            )}
            {stale && (
              <Button variant="primary" disabled={sending} onClick={starting ? start : () => input.current?.click()}>
                {starting ? "Fill again" : "Fill fresh workbook"}
              </Button>
            )}
          </>
        }
      >
        {stale && (
          <p className="meta" role="status">
            Figures, notes or reports changed after this workbook was filled.
          </p>
        )}
        <p className="fill-done">
          {!check && !stale && counts.written > 0 && (
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M3.5 8.5l3 3 6-7" />
            </svg>
          )}
          {`${counts.written} ${counts.written === 1 ? "figure" : "figures"} written`}
        </p>
        <dl className="fill-counts">
          {starting && (
            <>
              <dt>Kept from the workbook</dt>
              <dd>{counts.kept_in_workbook ?? 0}</dd>
            </>
          )}
          <dt>{starting ? "Not written" : "Skipped"}</dt>
          <dd>{counts.not_written}</dd>
          {!starting && (
            <>
              <dt>Notes</dt>
              <dd>{counts.notes}</dd>
            </>
          )}
        </dl>
        {left}
        {looking(fill) && <Status kind="working">Looking for places in the template</Status>}
        {fill.investigation === "failed" && (
          <div className="fill-failure" role="alert">
            <Status kind="failure">Search for places failed</Status>
            <p>{fill.investigation_error ?? "The search for places did not finish."}</p>
          </div>
        )}
        {groups.map(([reason, list]) => (
          <details key={reason} className="disclose fill-group">
            <summary>
              <span>{reason}</span>
              <span className="mono">{list.length}</span>
            </summary>
            <ul>
              {list.map((line) => (
                <li key={line.id}>{line.name}</li>
              ))}
            </ul>
          </details>
        ))}
        <div className="line">
          <span>{fill.template_filename}</span>
          {starting ? (
            <Button disabled={sending} onClick={start}>
              Fill again
            </Button>
          ) : (
            <Button onClick={() => input.current?.click()}>
              Replace
            </Button>
          )}
        </div>
        {!starting && picker}
        {errorLine}
      </Dialog>
    );
  }

  const filling = active(fill) || sending;
  if (starting === undefined) {
    return (
      <Dialog
        open={open}
        title="Fill mTool workbook"
        onClose={onClose}
        actions={
          <Button variant="quiet" onClick={onClose}>
            Cancel
          </Button>
        }
      >
        {errorLine || <Status kind="working">Loading</Status>}
      </Dialog>
    );
  }
  if (starting) {
    return (
      <Dialog
        open={open}
        title="Fill mTool workbook"
        onClose={onClose}
        actions={
          <>
            <Button variant="quiet" onClick={onClose}>
              Cancel
            </Button>
            <Button variant="primary" disabled={filling} onClick={start}>
              Fill workbook
            </Button>
          </>
        }
      >
        <div className="line">
          <span>{starting.filename}</span>
          {filling ? <Status kind="working">Filling</Status> : <span className="meta">Starting workbook</span>}
        </div>
        {left}
        {fill?.job_status === "failed" && (
          <div className="fill-failure" role="alert">
            <Status kind="failure">Fill failed</Status>
            <p>{fill.error ?? "The fill did not finish."}</p>
          </div>
        )}
        {errorLine}
      </Dialog>
    );
  }
  const name = file?.name ?? fill?.template_filename ?? null;
  return (
    <Dialog
      open={open}
      title="Fill mTool workbook"
      onClose={onClose}
      actions={
        <>
          <Button variant="quiet" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!file || filling} why={!file ? "Choose an mTool workbook first." : undefined} onClick={start}>
            Fill workbook
          </Button>
        </>
      }
    >
      <div className="line">
        <span className={name ? undefined : "meta"}>{name ?? "No workbook chosen"}</span>
        {filling ? (
          <Status kind="working">Filling</Status>
        ) : (
          <Button onClick={() => input.current?.click()}>
            {name ? "Replace" : "Choose workbook"}
          </Button>
        )}
      </div>
      {left}
      {picker}
      {fill?.job_status === "failed" && (
        <div className="fill-failure" role="alert">
          <Status kind="failure">Fill failed</Status>
          <p>{fill.error ?? "The fill did not finish."}</p>
        </div>
      )}
      {errorLine}
    </Dialog>
  );
}
