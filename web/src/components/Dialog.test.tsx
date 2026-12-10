import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Button } from "./Button";
import { Dialog } from "./Dialog";

function Harness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button onClick={() => setOpen(true)}>Open</Button>
      <Dialog
        open={open}
        title="Fill mTool workbook"
        onClose={() => setOpen(false)}
        actions={
          <>
            <Button variant="quiet" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary">Prepare</Button>
          </>
        }
      />
    </>
  );
}

describe("Dialog", () => {
  it("opens and closes with its buttons", () => {
    render(<Harness />);
    expect(screen.queryByRole("dialog")).toBeNull();
    screen.getByRole("button", { name: "Open" }).focus();
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(screen.getByRole("dialog", { name: "Fill mTool workbook" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Open" })).toHaveFocus();
  });

  it("is the browser's own modal dialog, named by its title, closed by Escape or a click outside", () => {
    const showModal = vi.spyOn(HTMLDialogElement.prototype, "showModal");
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    const dialog = screen.getByRole("dialog", { name: "Fill mTool workbook" });
    // showModal(): the browser closes off the page behind and keeps focus inside, so no trap is drawn by hand.
    expect(dialog.tagName).toBe("DIALOG");
    expect(showModal).toHaveBeenCalledTimes(1);
    expect(dialog).not.toHaveAttribute("aria-modal");
    // A click outside closes it in the browser (closedby), as does Escape.
    expect(dialog).toHaveAttribute("closedby", "any");
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Open" })).toBeInTheDocument();
    showModal.mockRestore();
  });

  it("tells its owner once when the browser closes it", () => {
    const onClose = vi.fn();
    render(<Dialog open title="Delete run" onClose={onClose} />);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
