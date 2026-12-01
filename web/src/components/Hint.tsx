import type { ReactNode } from "react";
import "./Hint.css";

/** The attribute that ties a button to its hint: the browser opens the hint on hover after a pause, at once
 * on keyboard focus, and closes it on Escape or when interest moves away (interest invokers, Chrome and
 * Edge). Spread it on the button: `<button {...hintFor(id)}>`. */
export function hintFor(id: string): Record<string, string> {
  return { interestfor: id };
}

/** A hint: the dark name label of an icon button ("tip"), or a white card with what lies behind a mark
 * ("card"). It sits in the top layer under its button, flips above it near the window's edge, and the
 * pointer can rest on it. One part for both jobs (docs/design.md, "Hints"). */
export function Hint({ id, kind = "tip", children }: { id: string; kind?: "tip" | "card"; children: ReactNode }) {
  return (
    <div id={id} className={kind === "tip" ? "hint-tip" : "hint-card"} {...{ popover: "hint" }}>
      {children}
    </div>
  );
}
