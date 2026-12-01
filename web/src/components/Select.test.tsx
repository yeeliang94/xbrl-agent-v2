import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Select } from "./Select";

const OPTIONS = [
  { value: "all", label: "All statuses" },
  { value: "review", label: "Review required" },
  { value: "failed", label: "Failed", disabled: true },
];

describe("Select", () => {
  it("is the browser's own select, named, showing the chosen choice", () => {
    render(<Select aria-label="Status" options={OPTIONS} value="review" onChange={() => {}} />);
    const box = screen.getByRole("combobox", { name: "Status" });
    expect(box.tagName).toBe("SELECT");
    expect(box).toHaveValue("review");
    expect(screen.getByRole("option", { name: "Failed" })).toBeDisabled();
  });

  it("reports a new choice once, and nothing when the same one is chosen again", () => {
    const onChange = vi.fn();
    render(<Select aria-label="Status" options={OPTIONS} value="all" onChange={onChange} />);
    const box = screen.getByRole("combobox", { name: "Status" });
    fireEvent.change(box, { target: { value: "review" } });
    expect(onChange).toHaveBeenCalledWith("review");
    onChange.mockClear();
    fireEvent.change(box, { target: { value: "all" } });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("is as wide as its longest choice, from every label held in the box, none of it page text", () => {
    const { container } = render(<Select aria-label="Status" options={OPTIONS} value="all" onChange={() => {}} />);
    const sizer = container.querySelector(".sel-size")!;
    expect([...sizer.children].map((s) => s.getAttribute("data-label"))).toEqual(["All statuses", "Review required", "Failed"]);
    expect(sizer).toHaveAttribute("aria-hidden", "true");
    expect(sizer.textContent).toBe("");
  });

  it("can be switched off and marked invalid", () => {
    render(<Select aria-label="Status" options={OPTIONS} value="all" onChange={() => {}} disabled aria-invalid />);
    const box = screen.getByRole("combobox", { name: "Status" });
    expect(box).toBeDisabled();
    expect(box).toHaveAttribute("aria-invalid", "true");
  });
});
