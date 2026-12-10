import { useRef } from "react";
import "./Count.css";

/** A small number beside a label. Nothing is shown for zero. A count of things the person must act on
 * is orange, as orange means "act here"; any other count is grey. A count that changes from one number to
 * another while it is on screen fades up once, so the change is noticed; a count that is simply shown, or
 * that comes back after being nothing, does not move. */
export function Count({ value, attention = false }: { value: number; attention?: boolean }) {
  const seen = useRef({ value, moves: 0, tick: false });
  if (seen.current.value !== value) {
    const tick = seen.current.value > 0 && value > 0;
    seen.current = { value, moves: seen.current.moves + 1, tick };
  }
  if (!value) return null;
  return (
    <span key={seen.current.moves} className={`cnt${attention ? " attention" : ""}${seen.current.tick ? " tick" : ""}`}>
      {value}
    </span>
  );
}
