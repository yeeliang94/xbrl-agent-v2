import { useId } from "react";
import { Hint, hintFor } from "../../components/Hint";
import { Status } from "../../components/Status";

/** The Reader could not settle this from the page: a grey "Check" label, as on the placement map. Its reason
 * shows in the app's hint card on hover or keyboard focus, never the browser's title box. */
export function Unsure({ reason }: { reason?: string }) {
  const hint = useId();
  if (!reason) return <Status kind="check">Check</Status>;
  return (
    <>
      <button type="button" className="unsure" {...hintFor(hint)}>
        <Status kind="check">Check</Status>
      </button>
      <Hint id={hint} kind="card">
        {reason}
      </Hint>
    </>
  );
}
