import { describe, expect, it } from "vitest";
import type { NeedsYouItem } from "../../api";
import { queueIndex } from "./ReviewQueue";

describe("The review queue", () => {
  it("follows the item opened when one note is in the list twice, so Next moves on", () => {
    const check: NeedsYouItem = { kind: "note_to_check", title: "14 Trade receivables", message: "", note_id: 14 };
    const gap: NeedsYouItem = { kind: "note_gap", title: "14 Trade receivables", message: "", note_id: 14 };
    const queue = [check, gap];
    const note = { kind: "note" as const, id: 14 };
    expect(queueIndex(queue, null, note, { ...gap })).toBe(1);
    expect(queueIndex(queue, null, note, { ...check })).toBe(0);
    // Opened another way (the sidebar), the first item for the note is meant.
    expect(queueIndex(queue, null, note, null)).toBe(0);
  });
});
