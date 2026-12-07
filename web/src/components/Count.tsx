import "./Count.css";

/** A small number beside a label. Nothing is shown for zero. A count of things the person must act on
 * is orange, as orange means "act here"; any other count is grey. */
export function Count({ value, attention = false }: { value: number; attention?: boolean }) {
  if (!value) return null;
  return <span className={attention ? "cnt attention" : "cnt"}>{value}</span>;
}
