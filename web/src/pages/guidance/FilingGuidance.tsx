import { useEffect, useState, type ReactNode } from "react";
import { api, errorMessage, type RunGuidance } from "../../api";
import "./GuidanceEditor.css";
import { Button } from "../../components/Button";
import { Panel } from "../../components/Panel";
import { TextArea } from "../../components/TextArea";

export function Priority() {
  return <details className="disclose"><summary>How the agent applies guidance</summary>
    <p>The audited report and filing requirements come first. For choices they leave open within the confirmed setup, instructions for this filing take priority, followed by company conventions and then firm conventions. The agent flags unresolved conflicts.</p>
  </details>;
}

/** One kind of guidance under its title: 16 inside it, 24 to the next (docs/design.md, Spacing). */
export function Group({ title, children }: { title: string; children: ReactNode }) {
  return <section className="sec guidance"><h3>{title}</h3>{children}</section>;
}

export function Lines({ lines }: { lines: string[] }) {
  return lines.length ? <>{lines.map(line => <p key={line}>{line}</p>)}</> : <p className="meta">No instructions.</p>;
}

export function useFilingGuidance(runId: number, company: string) {
  const [revision, refresh] = useState(0);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState<{runId: number; name: string; revision: number; data: RunGuidance; text: string}>();
  const [filing, setFiling] = useState("");
  const name = company.toLowerCase().replace(/[.,()\s]+/g, " ").trim();
  const initial = !draft || draft.runId !== runId;
  useEffect(() => {
    let live = true;
    setError("");
    function load() {
      api.previewGuidance(runId, name).then(data => {
        if (!live) return;
        setDraft(previous => {
          const same = previous?.runId === runId && previous.revision === revision &&
            previous.data.company_id === data.company_id && !data.unlinked && !previous.data.unlinked;
          // Preserve the original version with an unsaved edit so a concurrent change still gets a conflict.
          // A company not yet known keeps what the person typed for it while they finish its name.
          if (same && previous.text !== (previous.data.company?.lines.join("\n") ?? "")) {
            return { ...previous, name };
          }
          return { runId, name, revision, data, text: data.company?.lines.join("\n") ?? "" };
        });
      }, failure => { if (live) setError(errorMessage(failure)); });
    }
    if (initial) load();
    const timer = initial ? undefined : window.setTimeout(load, 250);
    return () => { live = false; window.clearTimeout(timer); };
  }, [runId, name, revision]);

  const current = draft?.runId === runId ? draft : undefined;
  const data = current?.data;
  const ready = current?.name === name && current.revision === revision && !error;
  const payload = ready && current && data ? {
    firm_version: data.firm.version, company_id: data.company_id,
    company_version: data.unlinked ? null : data.company?.version ?? 0,
    company_lines: data.unlinked ? [] : current.text.split("\n"),
    filing: filing.split("\n"),
  } : undefined;
  const panel = <Panel className="sec">
    <h2>Filing guidance</h2>
    <Priority />
    {error && <div className="line"><p className="error" role="alert">{error}</p>
      <Button onClick={() => refresh(n => n + 1)}>Reload</Button></div>}
    {current && data && <>
      <div className="guide-groups">
        <Group title="Firm conventions"><Lines lines={data.firm.lines} /></Group>
        <Group title="Company conventions for this and future filings">
          {data.unlinked ? <>
            <p>Saved from this company's earlier filings. They apply to this filing, and you can change them in Guidance once the run starts.</p>
            <Lines lines={data.company?.lines ?? []} />
          </> :
          <TextArea aria-label="Company conventions" placeholder="No instructions" value={current.text}
            onChange={e => setDraft({ ...current, text: e.target.value })} />}
        </Group>
        <Group title="This filing only">
          <TextArea aria-label="This filing only" placeholder="No instructions" value={filing} onChange={e => setFiling(e.target.value)} />
        </Group>
      </div>
      {/* Reload stays: a start refused because someone else changed the guidance asks the person to reload it. */}
      <div className="bar guidance-actions">
        <Button variant="quiet" disabled={!filing} onClick={() => setFiling("")}>Clear filing instructions</Button>
        <Button variant="quiet" onClick={() => refresh(n => n + 1)}>Reload conventions</Button>
      </div>
    </>}
  </Panel>;
  return { payload, panel };
}
