import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { forgetSaved, saving, useSaving } from "./saving";

function Said() {
  return <p data-testid="said">{useSaving()}</p>;
}

describe("Saving and Saved", () => {
  afterEach(() => act(() => forgetSaved()));

  it("says Saving while a save is on its way, then Saved with the time", async () => {
    render(<Said />);
    let finish = (_: boolean) => {};
    let work: Promise<boolean>;
    act(() => void (work = saving(() => new Promise<boolean>((r) => (finish = r)))));
    expect(screen.getByTestId("said")).toHaveTextContent("Saving");
    await act(async () => {
      finish(true);
      await work;
    });
    expect(screen.getByTestId("said").textContent).toMatch(/^Saved \d\d:\d\d$/);
  });

  it("keeps the last Saved when a save had nothing to send or failed", async () => {
    render(<Said />);
    await act(() => saving(async () => true));
    const before = screen.getByTestId("said").textContent;
    await act(() => saving(async () => null));
    await act(() => saving(async () => Promise.reject(new Error("no"))).catch(() => {}));
    expect(screen.getByTestId("said").textContent).toBe(before);
  });

  it("says nothing on a new screen about a save the last screen left on its way", async () => {
    render(<Said />);
    let finish = (_: boolean) => {};
    let old: Promise<boolean>;
    act(() => void (old = saving(() => new Promise<boolean>((r) => (finish = r)))));
    act(() => forgetSaved());
    expect(screen.getByTestId("said")).toHaveTextContent("");
    await act(() => saving(async () => true));
    expect(screen.getByTestId("said").textContent).toMatch(/^Saved/);
    await act(async () => {
      finish(true);
      await old;
    });
    expect(screen.getByTestId("said").textContent).toMatch(/^Saved/);
  });
});
