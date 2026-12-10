import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Guidance } from "../../api";
import { forgetSaved } from "../../saving";
import { GuidanceEditor } from "./GuidanceEditor";

describe("GuidanceEditor", () => {
  afterEach(() => act(() => forgetSaved()));

  it("sends one change at a time, so a second Enter during a save is not refused as out of date", async () => {
    const first: Guidance = { version: 1, lines: [] } as unknown as Guidance;
    let finish = (_: Guidance) => {};
    const save = vi.fn(() => new Promise<Guidance>((r) => (finish = r)));
    render(<GuidanceEditor title="Guidance" load={async () => first} save={save} />);

    const box = await screen.findByRole("textbox", { name: "Add to guidance" });
    fireEvent.change(box, { target: { value: "Use the printed order" } });
    fireEvent.keyDown(box, { key: "Enter" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith(1, ["Use the printed order"]);

    await act(async () => finish({ version: 2, lines: ["Use the printed order"] } as unknown as Guidance));
    expect(await screen.findByText("Use the printed order")).toBeInTheDocument();
  });
});
