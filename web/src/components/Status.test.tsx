import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Status, type StatusKind } from "./Status";

describe("Status", () => {
  it.each<StatusKind>(["finished", "attention", "check", "neutral", "failure"])("shows only the word for %s", (kind) => {
    const { container } = render(<Status kind={kind}>Word</Status>);
    expect(screen.getByText("Word")).toHaveAttribute("data-kind", kind);
    expect(container.querySelector(".spin")).toBeNull();
    expect(container.querySelector(".status-dot")).toBeNull();
  });

  it("shows the spinner beside the word while working", () => {
    const { container } = render(<Status kind="working">Extracting</Status>);
    expect(screen.getByText("Extracting")).toHaveAttribute("data-kind", "working");
    expect(container.querySelector(".spin")).not.toBeNull();
  });
});
