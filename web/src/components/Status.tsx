import { Spinner } from "./Spinner";
import "./Status.css";

export type StatusKind = "finished" | "attention" | "check" | "neutral" | "failure" | "working";

/**
 * A status is a word in a small label, with no dot (docs/design.md).
 * It is grey for every normal state. Attention (the user must review) has the
 * orange tint and a failure the red tint. Working keeps its spinner.
 */
export function Status({ kind, children }: { kind: StatusKind; children: string }) {
  return (
    <span className={`status ${kind}`} data-kind={kind}>
      {kind === "working" && <Spinner small />}
      {children}
    </span>
  );
}
