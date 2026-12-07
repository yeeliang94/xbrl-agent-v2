import { Count } from "./Count";
import "./Tabs.css";

export interface TabOption<T extends string> {
  value: T;
  label: string;
  /** A small number after the label. Nothing is shown for zero. */
  count?: number;
  /** The count is of things the person must act on, so it shows in orange. */
  attention?: boolean;
}

export interface TabsProps<T extends string> {
  label: string;
  options: TabOption<T>[];
  value: T;
  onChange: (value: T) => void;
  /** The id of the element the tabs show. Each tab's id is `tabId(panelId, value)`, so two tab bars on one
   * screen never share an id. */
  panelId: string;
  className?: string;
}

/** The id of one tab, for the panel's aria-labelledby. */
export const tabId = (panelId: string, value: string) => `${panelId}-tab-${value}`;

/** Views of one thing. One Tab stop: the browser moves between the tabs with the arrow keys, Home and End
 * (focusgroup, Chrome and Edge), and the tab with focus is the one shown. The orange underline is a border,
 * so it stays in Windows high contrast, and it slides to the new tab (Modern Web Guidance, tabs). */
export function Tabs<T extends string>({ label, options, value, onChange, panelId, className }: TabsProps<T>) {
  return (
    <div className={className ? `tabs ${className}` : "tabs"} role="tablist" aria-label={label} {...{ focusgroup: "tablist nomemory" }}>
      {options.map((option) => {
        const on = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="tab"
            id={tabId(panelId, option.value)}
            aria-selected={on}
            {...(on ? { focusgroupstart: "" } : {})}
            onClick={() => !on && onChange(option.value)}
            onFocus={() => !on && onChange(option.value)}
          >
            {option.label}
            {option.count !== undefined && <Count value={option.count} attention={option.attention} />}
          </button>
        );
      })}
    </div>
  );
}
