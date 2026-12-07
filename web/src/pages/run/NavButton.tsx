import { useId, useLayoutEffect, useRef, useState, type ButtonHTMLAttributes } from "react";
import { Hint, hintFor } from "../../components/Hint";

/** A sidebar link whose name may be cut short. Only when it is cut does the full name show, in the app's
 * hint on hover or keyboard focus, never the browser's title box (docs/design.md, "Hints"). */
export function NavButton({ name, children, ...rest }: { name: string } & ButtonHTMLAttributes<HTMLButtonElement>) {
  const hint = useId();
  const button = useRef<HTMLButtonElement>(null);
  const [cut, setCut] = useState(false);
  useLayoutEffect(() => {
    // A split note's title is the part that gives way; any other link's words are its first visible span.
    const words =
      button.current?.querySelector<HTMLElement>(".nav-split > span:first-child") ??
      button.current?.querySelector<HTMLElement>(":scope > span:not(.visually-hidden)");
    if (!words) return;
    const measure = () => setCut(words.scrollWidth > words.clientWidth);
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(words);
    return () => watch.disconnect();
  }, [name]);
  return (
    <>
      <button ref={button} type="button" {...rest} {...(cut ? hintFor(hint) : {})}>
        {children}
      </button>
      {cut && <Hint id={hint}>{name}</Hint>}
    </>
  );
}
