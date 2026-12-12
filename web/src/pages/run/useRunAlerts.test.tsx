import { fireEvent, render, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, afterEach } from "vitest";
import type { RunDetail } from "../../api";
import { CommentBox } from "./CommentBox";
import { useRunAlerts } from "./useRunAlerts";

function Harness({ run, busy, waiting }: { run: RunDetail | null; busy: boolean; waiting: boolean }) {
  useRunAlerts(run, busy, waiting);
  return null;
}

const sampleRun = (status: string): RunDetail =>
  ({ id: 1, company: "Acme Sdn Bhd", status } as unknown as RunDetail);

describe("useRunAlerts", () => {
  const originalHidden = Object.getOwnPropertyDescriptor(document, "hidden");

  afterEach(() => {
    if (originalHidden) Object.defineProperty(document, "hidden", originalHidden);
    document.title = "XBRL Agent";
  });

  it("prefixes document.title when a run finishes in a hidden tab and restores on focus", () => {
    document.title = "Acme Sdn Bhd - XBRL Agent";
    Object.defineProperty(document, "hidden", { value: true, configurable: true });

    const { rerender } = render(<Harness run={sampleRun("extracting")} busy={true} waiting={false} />);
    expect(document.title).toBe("Acme Sdn Bhd - XBRL Agent");

    rerender(<Harness run={sampleRun("in_review")} busy={false} waiting={false} />);
    expect(document.title).toBe("In review - Acme Sdn Bhd - XBRL Agent");

    Object.defineProperty(document, "hidden", { value: false, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    expect(document.title).toBe("Acme Sdn Bhd - XBRL Agent");
  });

  it("marks Review required when a scope question opens while hidden", () => {
    document.title = "Acme Sdn Bhd - XBRL Agent";
    Object.defineProperty(document, "hidden", { value: true, configurable: true });

    const { rerender } = render(<Harness run={sampleRun("extracting")} busy={true} waiting={false} />);
    rerender(<Harness run={sampleRun("needs_answer")} busy={true} waiting={true} />);
    expect(document.title).toBe("Review required - Acme Sdn Bhd - XBRL Agent");
  });
});

describe("CommentBox draft persistence", () => {
  afterEach(() => {
    sessionStorage.clear();
  });

  it("clears the saved draft when submitting unmounts the box immediately", async () => {
    function Wrapper() {
      const [open, setOpen] = useState(true);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>Reopen</button>
          {open && (
            <CommentBox
              draftKey="test-comment-draft"
              onAdd={async () => {
                setOpen(false);
              }}
            />
          )}
        </>
      );
    }

    const { getByLabelText, getByText } = render(<Wrapper />);
    fireEvent.change(getByLabelText("Comment for the agent"), { target: { value: "Wrong sign" } });
    expect(sessionStorage.getItem("test-comment-draft")).toBe("Wrong sign");

    fireEvent.click(getByText("Add comment"));
    await waitFor(() => expect(sessionStorage.getItem("test-comment-draft")).toBeNull());

    fireEvent.click(getByText("Reopen"));
    expect((getByLabelText("Comment for the agent") as HTMLTextAreaElement).value).toBe("");
  });
});
