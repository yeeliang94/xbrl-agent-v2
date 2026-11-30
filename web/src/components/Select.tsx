import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import "./Field.css";
import "./Select.css";

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps {
  options: SelectOption[];
  value: string;
  onChange: (value: string) => void;
  className?: string;
  disabled?: boolean;
  id?: string;
  "aria-label"?: string;
  "aria-labelledby"?: string;
  "aria-invalid"?: boolean;
}

/** One dropdown for the whole app, drawn in the app's look (prototypes/dropdown-prototype.html, owner
 * approved 30 November 2026) instead of the computer's own menu. The box is as wide as its longest choice
 * unless a parent sets its width. The list opens below the box, or above it when there is no room, and
 * sits on top of everything, dialogs included. Keyboard: arrows, Home, End, Enter, Space, Escape, and
 * typing a few letters jumps to a matching choice. */
export function Select({ options, value, onChange, className, disabled = false, id, ...aria }: SelectProps) {
  const listId = useId();
  const ownId = useId();
  const buttonId = id ?? ownId;
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [place, setPlace] = useState<{ left: number; top?: number; bottom?: number; minWidth: number } | null>(null);
  const typed = useRef({ text: "", at: 0 });

  const usable = options.map((o, i) => (o.disabled ? -1 : i)).filter((i) => i >= 0);
  const current = options.findIndex((o) => o.value === value);

  function show() {
    if (disabled || open) return;
    setActive(current >= 0 && !options[current].disabled ? current : (usable[0] ?? -1));
    setOpen(true);
    button.current?.focus(); // Safari and Firefox on a Mac do not focus a clicked button; the keys need it
  }
  function hide() {
    setOpen(false);
    setPlace(null);
  }
  function choose(index: number) {
    const option = options[index];
    if (!option || option.disabled || disabled) return;
    hide();
    if (option.value !== value) onChange(option.value);
  }
  function step(by: number) {
    const at = usable.indexOf(active);
    setActive(at < 0 ? (usable[0] ?? -1) : usable[Math.max(0, Math.min(usable.length - 1, at + by))]);
  }

  // A box that is switched off while its list is open closes the list.
  useEffect(() => {
    if (disabled) hide();
  }, [disabled]);

  // Place the list against the box: below it, or above it when the window has no room below. The list is
  // drawn hidden first, so its height (capped by --select-list-max-h) and its gap (its margin) come from
  // the stylesheet.
  useLayoutEffect(() => {
    if (!open || !button.current || !list.current) return;
    const box = button.current.getBoundingClientRect();
    const gap = parseFloat(getComputedStyle(list.current).marginTop) || 0;
    const height = list.current.offsetHeight + gap * 2;
    const below = window.innerHeight - box.bottom;
    const up = below < height && box.top > below;
    // A list wider than the room to the box's right lines up with the box's right edge instead.
    const width = Math.max(list.current.offsetWidth, box.width);
    const left = box.left + width > window.innerWidth - gap ? Math.max(gap, box.right - width) : box.left;
    setPlace(up
      ? { left, bottom: window.innerHeight - box.top, minWidth: box.width }
      : { left, top: box.bottom, minWidth: box.width });
  }, [open]);

  // Keep the active choice in view as the arrows move it.
  useEffect(() => {
    if (open && active >= 0) list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView?.({ block: "nearest" });
  }, [open, active, place]);

  // A press outside the box and the list, scrolling the page or resizing the window closes the list, as
  // the computer's own does.
  useEffect(() => {
    if (!open) return;
    const inside = (target: EventTarget | null) =>
      target instanceof Node && (!!list.current?.contains(target) || !!button.current?.contains(target));
    const press = (event: Event) => !inside(event.target) && hide();
    const scroll = (event: Event) => !list.current?.contains(event.target as Node) && hide();
    document.addEventListener("pointerdown", press, true);
    window.addEventListener("scroll", scroll, true);
    window.addEventListener("resize", hide);
    return () => {
      document.removeEventListener("pointerdown", press, true);
      window.removeEventListener("scroll", scroll, true);
      window.removeEventListener("resize", hide);
    };
  }, [open]);

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const key = event.key;
    if (!open) {
      if (key === "ArrowDown" || key === "ArrowUp" || key === "Enter" || key === " ") {
        event.preventDefault();
        show();
      }
      return;
    }
    if (key === "ArrowDown") step(1);
    else if (key === "ArrowUp") step(-1);
    else if (key === "Home") setActive(usable[0] ?? -1);
    else if (key === "End") setActive(usable[usable.length - 1] ?? -1);
    else if (key === "Enter" || key === " ") choose(active);
    else if (key === "Escape") {
      event.stopPropagation(); // closes the list, not the dialog around it
      hide();
    } else if (key === "Tab") {
      hide();
      return;
    } else if (key.length === 1) {
      const now = Date.now();
      typed.current = { text: (now - typed.current.at < 600 ? typed.current.text : "") + key.toLowerCase(), at: now };
      const hit = usable.find((i) => options[i].label.trimStart().toLowerCase().startsWith(typed.current.text));
      if (hit !== undefined) setActive(hit);
    } else return;
    event.preventDefault();
  }

  return (
    <>
      <button
        ref={button}
        type="button"
        role="combobox"
        id={buttonId}
        className={["in", "sel", className ?? ""].filter(Boolean).join(" ")}
        value={value}
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-activedescendant={open && active >= 0 ? `${listId}-${active}` : undefined}
        aria-label={aria["aria-label"]}
        aria-labelledby={aria["aria-labelledby"]}
        aria-invalid={aria["aria-invalid"]}
        onClick={() => (open ? hide() : show())}
        onKeyDown={onKeyDown}
        onBlur={hide}
      >
        {/* Every label sits in the same spot, the chosen one visible, so the box is as wide as the longest. */}
        <span className="sel-v">
          {options.map((o, i) => (
            <span key={o.value} className={i === current ? "on" : undefined} aria-hidden={i !== current}>
              {o.label}
            </span>
          ))}
        </span>
      </button>
      {open &&
        createPortal(
          <ul
            ref={list}
            id={listId}
            role="listbox"
            aria-labelledby={buttonId}
            className={place?.bottom !== undefined ? "sel-list up" : "sel-list"}
            style={place ? { left: place.left, top: place.top, bottom: place.bottom, minWidth: place.minWidth } : { visibility: "hidden" }}
            onMouseDown={(event) => event.preventDefault()}
          >
            {options.map((o, i) => (
              <li
                key={o.value}
                id={`${listId}-${i}`}
                role="option"
                data-index={i}
                data-value={o.value}
                aria-selected={i === current}
                aria-disabled={o.disabled || undefined}
                className={i === active ? "act" : undefined}
                onMouseMove={() => !o.disabled && active !== i && setActive(i)}
                onClick={() => choose(i)}
              >
                <span>{o.label}</span>
              </li>
            ))}
          </ul>,
          document.body,
        )}
    </>
  );
}
