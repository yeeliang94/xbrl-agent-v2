import { describe, expect, it } from "vitest";
import { hrefFor, routeFromHash } from "../../router";
import { readView, titleOf, viewOf } from "./runView";

describe("The run screen's address", () => {
  it("carries what is on screen, so Back and a reload come back to it", () => {
    expect(routeFromHash("#/runs/214")).toEqual({ name: "run", runId: 214 });
    expect(routeFromHash("#/runs/214/SOPL")).toEqual({ name: "run", runId: 214, view: "SOPL" });
    expect(routeFromHash("#/runs/214/notes/12")).toEqual({ name: "run", runId: 214, view: "notes/12" });
    expect(routeFromHash("#/runs/214/setup")).toEqual({ name: "setup", runId: 214 });
    expect(hrefFor({ name: "run", runId: 214, view: "notes/12" })).toBe("#/runs/214/notes/12");
  });

  it("names a statement, a page, a note or a missing field, and reads each back", () => {
    expect(viewOf("SOFP", null)).toBe("SOFP");
    expect(viewOf("checks", null)).toBe("checks");
    expect(viewOf("notes", { kind: "note", id: 12 })).toBe("notes/12");
    expect(viewOf("notes", { kind: "missing", id: 4 })).toBe("missing/4");
    expect(viewOf("notes", { kind: "template", templateId: "t", name: "List of notes" })).toBeNull();
    expect(readView("notes/12")).toEqual({ note: { kind: "note", id: 12 } });
    expect(readView("missing/4")).toEqual({ note: { kind: "missing", id: 4 } });
    expect(readView("SOPL")).toEqual({ section: "SOPL" });
  });

  it("names the browser tab by the screen, then the run, then the app", () => {
    expect(titleOf("Note 14", "Halcyon Berhad")).toBe("Note 14 · Halcyon Berhad · XBRL Agent");
    expect(titleOf("", "Halcyon Berhad")).toBe("Halcyon Berhad · XBRL Agent");
  });
});
