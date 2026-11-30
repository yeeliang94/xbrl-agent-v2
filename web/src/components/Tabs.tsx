import { useRef, type KeyboardEvent } from "react";
import { Count } from "./Count";
import "./Tabs.css";

export interface TabOption<T extends string> {
  value: T;
  label: string;
  /** A small number after the label. Nothing is shown for zero. */
  count?: number;
}

export interface TabsProps<T extends string> {
  label: string;
  options: TabOption<T>[];
  value: T;
  onChange: (value: T) => void;
  /** The id of the element the tabs show; each tab is `tab-<value>`. */
  panelId: string;
  className?: string;
}

/** Views of one thing. Arrow keys move between the tabs. */
export function Tabs<T extends string>({ label, options, value, onChange, panelId, className }: TabsProps<T>) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    let next: number | undefined;
    if (step) next = (index + step + options.length) % options.length;
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = options.length - 1;
    if (next === undefined) return;
    event.preventDefault();
    onChange(options[next].value);
    refs.current[next]?.focus();
  }

  return (
    <div className={className ? `tabs ${className}` : "tabs"} role="tablist" aria-label={label}>
      {options.map((option, index) => {
        const on = option.value === value;
        return (
          <button
            key={option.value}
            ref={(el) => {
              refs.current[index] = el;
            }}
            type="button"
            role="tab"
            id={`tab-${option.value}`}
            aria-selected={on}
            aria-controls={panelId}
            tabIndex={on ? 0 : -1}
            className={on ? "on" : undefined}
            onClick={() => onChange(option.value)}
            onKeyDown={(event) => onKeyDown(event, index)}
          >
            {option.label}
            {option.count !== undefined && <Count value={option.count} />}
          </button>
        );
      })}
    </div>
  );
}
