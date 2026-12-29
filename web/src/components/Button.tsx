import { useId, type ButtonHTMLAttributes, type MouseEvent, type ReactNode } from "react";
import { Hint, hintFor } from "./Hint";
import "./Button.css";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "outline" | "quiet" | "destructive";
  size?: "normal" | "small";
  icon?: ReactNode;
  /** Why the button cannot act now, in one sentence ("Place the note in a field first."). Given, an
   * unavailable button stays focusable and says it in the app's hint (docs/design.md, "Unavailable"). */
  why?: string;
}

export function Button({ variant = "outline", size = "normal", icon, className, children, type = "button", why, disabled, onClick, ...rest }: ButtonProps) {
  const hint = useId();
  const classes = ["btn", variant, size === "small" ? "sm" : "", className ?? ""].filter(Boolean).join(" ");
  const explained = Boolean(disabled && why);
  function click(event: MouseEvent<HTMLButtonElement>) {
    if (explained) {
      event.preventDefault();
      return;
    }
    onClick?.(event);
  }
  return (
    <>
      <button
        type={type}
        className={classes}
        disabled={disabled && !explained}
        aria-disabled={explained || undefined}
        onClick={click}
        {...(explained ? hintFor(hint) : {})}
        {...rest}
      >
        {icon}
        {children}
      </button>
      {explained && <Hint id={hint}>{why}</Hint>}
    </>
  );
}
