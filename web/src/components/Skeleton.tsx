import "./Skeleton.css";

/** What a list shows while it loads: still grey bars where its rows will be, so nothing shifts when they
 * arrive (docs/design.md, Feedback after an action). The words are for screen readers. */
export function Skeleton({ label, rows = 5 }: { label: string; rows?: number }) {
  return (
    <div className="skel" role="status" aria-label={label}>
      <b>{label}</b>
      {Array.from({ length: rows }, (_, i) => (
        <span key={i} />
      ))}
    </div>
  );
}
