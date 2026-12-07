import { describe, expect, it } from "vitest";
import { hrefFor, routeFromHash } from "../../router";
import { readView, viewOf } from "./runView";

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
    expect(readView("SOPL")).toEqual({ section: "SOPL", sheet: 0 });
  });

  it("names a statement's sub-sheet by its number, the main sheet by the statement alone", () => {
    expect(viewOf("SOFP", null, 0)).toBe("SOFP");
    expect(viewOf("SOFP", null, 1)).toBe("SOFP/2");
    expect(readView("SOFP/2")).toEqual({ section: "SOFP", sheet: 1 });
    expect(routeFromHash("#/runs/214/SOFP/2")).toEqual({ name: "run", runId: 214, view: "SOFP/2" });
  });
});
