import { useEffect, useState } from "react";
import { api, errorMessage, type GuidancePage } from "../../api";
import "./GuidanceEditor.css";
import { Button } from "../../components/Button";
import { Panel } from "../../components/Panel";
import { TextArea } from "../../components/TextArea";
import { saving } from "../../saving";
import { stamp } from "../settings/words";
import { Lines } from "./FilingGuidance";

export function FirmConventions({ locked }: { locked: boolean }) {
  const [page, setPage] = useState<GuidancePage>();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  function show(data: GuidancePage) {
    setPage(data);
    setDraft(data.guidance.lines.join("\n"));
  }
  useEffect(() => {
    let live = true;
    api.firmGuidance().then(data => { if (live) show(data); }, e => { if (live) setError(errorMessage(e)); });
    return () => { live = false; };
  }, []);

  async function act(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try { await work(); }
    catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }

  return <Panel className="sec">
    <h2>Firm conventions</h2>
    {page && <>
      {locked ? <Lines lines={page.guidance.lines} /> : <>
        <p>Changes apply to future filings.</p>
        <TextArea aria-label="Firm conventions" disabled={busy} value={draft} placeholder="No conventions"
          onChange={event => { setDraft(event.target.value); setNotice(""); }} />
        <div className="bar guidance-actions">
          <Button variant="quiet" disabled={busy || !page.defaults} onClick={() => {
            setDraft(page.defaults!.join("\n"));
            setNotice("Default ready to review. Save changes to apply it.");
          }}>Restore default</Button>
          <Button disabled={busy || draft === page.guidance.lines.join("\n")} onClick={() => act(async () => {
            show(await saving(() => api.saveFirmGuidance(page.guidance.version, draft.split("\n"))));
            setNotice("Firm conventions saved.");
          })}>Save changes</Button>
        </div>
      </>}
      <details className="disclose">
        <summary>Version history</summary>
        {page.versions.length === 0 && <p>No previous versions.</p>}
        {page.versions.map(v => <div className="line" key={v.version}>
          <span>Version {v.version} by {v.saved_by} on {stamp(v.saved_at)}</span>
          {!locked && <Button variant="quiet" disabled={busy} onClick={() => act(async () => {
            setDraft((await api.firmVersion(v.version)).guidance.lines.join("\n"));
            setNotice("Version " + v.version + " loaded for review.");
          })}>Load version {v.version}</Button>}
        </div>)}
      </details>
    </>}
    {notice && <p role="status">{notice}</p>}
    {error && <div className="line"><p role="alert" className="error">{error}</p>
      <Button disabled={busy} onClick={() => act(async () => show(await api.firmGuidance()))}>Reload</Button></div>}
  </Panel>;
}
