import { Status } from "../../components/Status";

/** The Reader could not settle this from the page: a grey "Check" label, as on the placement map, with the reason on hover. */
export function Unsure({ reason }: { reason?: string }) {
  return (
    <span className="unsure" title={reason || "Check this"}>
      <Status kind="check">Check</Status>
    </span>
  );
}
