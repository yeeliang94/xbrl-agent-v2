import "./Failure.css";

/** A failure on a screen: a red-tint box with what did not happen and the server's sentence. */
export function Failure({ label, children }: { label: string; children: string }) {
  return (
    <div className="failure-box" role="alert" data-kind="failure">
      <span className="failure-label">{label}</span>
      <p>{children}</p>
    </div>
  );
}
