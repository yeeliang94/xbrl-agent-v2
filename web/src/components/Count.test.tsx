import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Count } from "./Count";

const shown = (c: HTMLElement) => c.querySelector(".cnt");

describe("Count", () => {
  it("shows nothing for zero and a still number when it first appears", () => {
    const { container, rerender } = render(<Count value={0} />);
    expect(shown(container)).toBeNull();
    rerender(<Count value={3} />);
    expect(shown(container)).toHaveTextContent("3");
    expect(shown(container)).not.toHaveClass("tick");
  });

  it("moves once when one number becomes another, and not when a count comes back from nothing", () => {
    const { container, rerender } = render(<Count value={3} attention />);
    expect(shown(container)).not.toHaveClass("tick");
    rerender(<Count value={4} attention />);
    expect(shown(container)).toHaveClass("tick", "attention");
    rerender(<Count value={0} attention />);
    rerender(<Count value={2} attention />);
    expect(shown(container)).not.toHaveClass("tick");
  });
});
