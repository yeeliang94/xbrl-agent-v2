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

/** One dropdown for the whole app: the browser's own select, drawn in the app's look (customizable select,
 * Chrome and Edge; Modern Web Guidance, branded select styling). The browser opens the list in the top
 * layer, above any dialog, places it under the box or above it near the window's edge, and handles every
 * key: arrows, Home, End, Enter, Space, Escape and typing to jump. The box is as wide as its longest choice
 * unless a parent sets its width, so it never changes width when a choice is made. */
export function Select({ options, value, onChange, className, disabled = false, id, ...aria }: SelectProps) {
  return (
    <span className={["sel-box", className ?? ""].filter(Boolean).join(" ")}>
      {/* Every label in one spot, unseen and unheard (drawn from the attribute, so it is no text of the page or
          of a label around the box): the box takes the longest one's width. */}
      <span className="sel-size" aria-hidden="true">
        {options.map((o) => (
          <span key={o.value} data-label={o.label} />
        ))}
      </span>
      <select
        id={id}
        className="in sel-in"
        value={value}
        disabled={disabled}
        aria-label={aria["aria-label"]}
        aria-labelledby={aria["aria-labelledby"]}
        aria-invalid={aria["aria-invalid"]}
        onChange={(e) => e.target.value !== value && onChange(e.target.value)}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
    </span>
  );
}
