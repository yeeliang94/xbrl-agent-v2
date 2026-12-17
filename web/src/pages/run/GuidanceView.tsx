import { useEffect, useState } from "react";
import { api, errorMessage, type RunGuidance } from "../../api";
import { CompanyGuidance } from "../guidance/CompanyGuidance";
import { Group, Lines, Priority } from "../guidance/FilingGuidance";

export function GuidanceView({ runId }: { runId: number }) {
  const [data, setData] = useState<RunGuidance>();
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    setData(undefined);
    setError("");
    api.runGuidance(runId).then(g => { if (live) setData(g); }, e => { if (live) setError(errorMessage(e)); });
    return () => { live = false; };
  }, [runId]);
  const saved = data?.snapshot;
  return <>
    <div className="wh"><h2>Guidance</h2></div>
    <div className="wb guidance-body">
      {error && <p role="alert" className="error">{error}</p>}
      {data && <>
        {saved ? <>
          <Group title={saved.origin === "setup" ? "Guidance used for this filing" : "Guidance from the resumed run"}><Priority /></Group>
          <Group title="Firm conventions"><Lines lines={saved.firm.lines} /></Group>
          <Group title="Company conventions"><Lines lines={saved.company.lines} /></Group>
          <Group title="This filing only"><Lines lines={saved.filing} /></Group>
        </> : <Group title="Current firm conventions">
          <p>No guidance record from setup is available.</p>
          <Lines lines={data.firm.lines} />
        </Group>}
        {data.company_id === null ? <p className="meta">This run has no company yet.</p> :
          <CompanyGuidance key={data.company_id} plain companyId={data.company_id} title={saved ? "Company conventions for future filings" : "For this company"} />}
      </>}
    </div>
  </>;
}
