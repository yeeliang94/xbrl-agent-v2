import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Select } from "./Select";

const OPTIONS = [
  { value: "", label: "Any status" },
  { value: "working", label: "Working" },
  { value: "blocked", label: "Blocked", disabled: true },
  { value: "failed", label: "Failed" },
];

function Host({ onChange = () => {} }: { onChange?: (v: string) => void }) {
  const [value, setValue] = useState("");
  return <Select aria-label="Status" options={OPTIONS} value={value} onChange={(v) => { setValue(v); onChange(v); }} />;
}

describe("Select", () => {
  it("shows the chosen label and opens the app's own list with the choice ticked", () => {
    render(<Host />);
    const box = screen.getByRole("combobox", { name: "Status" });
    expect(box).toHaveTextContent("Any status");
    fireEvent.click(box);
    expect(box).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("option", { name: "Any status" })).toHaveAttribute("aria-selected", "true");
  });

  it("picks with the arrows and Enter, skipping a choice that cannot be used", () => {
    const changed = vi.fn();
    render(<Host onChange={changed} />);
    const box = screen.getByRole("combobox", { name: "Status" });
    fireEvent.keyDown(box, { key: "ArrowDown" });
    fireEvent.keyDown(box, { key: "ArrowDown" });
    fireEvent.keyDown(box, { key: "ArrowDown" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(changed).toHaveBeenCalledWith("failed");
    expect(box).toHaveTextContent("Failed");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("ignores a click on a choice that cannot be used, and Escape closes without choosing", () => {
    const changed = vi.fn();
    render(<Host onChange={changed} />);
    const box = screen.getByRole("combobox", { name: "Status" });
    fireEvent.click(box);
    fireEvent.click(screen.getByRole("option", { name: "Blocked" }));
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    fireEvent.keyDown(box, { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(changed).not.toHaveBeenCalled();
  });

  it("jumps to a choice when its first letters are typed", () => {
    const changed = vi.fn();
    render(<Host onChange={changed} />);
    const box = screen.getByRole("combobox", { name: "Status" });
    fireEvent.click(box);
    fireEvent.keyDown(box, { key: "w" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(changed).toHaveBeenCalledWith("working");
  });

  it("does not open when disabled", () => {
    render(<Select aria-label="Status" options={OPTIONS} value="" onChange={() => {}} disabled />);
    fireEvent.click(screen.getByRole("combobox", { name: "Status" }));
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("jumps past the indent a nested choice is drawn with", () => {
    const changed = vi.fn();
    const nested = [{ value: "a", label: "  Assets" }, { value: "r", label: "    Revenue" }];
    render(<Select aria-label="Field" options={nested} value="a" onChange={changed} />);
    const box = screen.getByRole("combobox", { name: "Field" });
    fireEvent.click(box);
    fireEvent.keyDown(box, { key: "r" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(changed).toHaveBeenCalledWith("r");
  });

  it("closes on a press outside, and when the box is switched off while open", () => {
    const { rerender } = render(<Select aria-label="Status" options={OPTIONS} value="" onChange={() => {}} />);
    const box = screen.getByRole("combobox", { name: "Status" });
    fireEvent.click(box);
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("listbox")).toBeNull();
    fireEvent.click(box);
    rerender(<Select aria-label="Status" options={OPTIONS} value="" onChange={() => {}} disabled />);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("names its list after the box", () => {
    render(<label>Amounts in <Select options={OPTIONS} value="" onChange={() => {}} /></label>);
    fireEvent.click(screen.getByRole("combobox", { name: /Amounts in/ }));
    expect(screen.getByRole("listbox", { name: /Amounts in/ })).toBeInTheDocument();
  });
});
