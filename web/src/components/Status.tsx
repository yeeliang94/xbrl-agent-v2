import { Spinner } from "./Spinner";
import "./Status.css";

export type StatusKind = "finished" | "attention" | "check" | "neutral" | "failure" | "working";

/**
 * A status is a plain word, with no fill and no dot (docs/design.md).
 * It is grey for every normal state, orange when the person must act and red
 * for a failure. Working keeps its spinner.
 */
export function Status({ kind, children }: { kind: StatusKind; children: string }) {
  return (
    <span className={`status ${kind}`} data-kind={kind}>
      {kind === "working" && <Spinner small />}
      {children}
    </span>
  );
}
