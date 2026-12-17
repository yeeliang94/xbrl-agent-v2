import { useCallback } from "react";
import { api } from "../../api";
import { GuidanceEditor } from "./GuidanceEditor";

/** `title` is the section's name: on the run's Guidance panel, which already says "Guidance", it is shorter. */
export function CompanyGuidance({ companyId, plain = false, title = "Guidance for this company" }: { companyId: number; plain?: boolean; title?: string }) {
  const load = useCallback(() => api.companyGuidance(companyId).then((r) => r.guidance), [companyId]);
  const save = useCallback((basedOn: number, lines: string[]) => api.saveCompanyGuidance(companyId, basedOn, lines).then((r) => r.guidance), [companyId]);
  return <GuidanceEditor plain={plain} title={title} name="Guidance for this company" load={load} save={save} />;
}
