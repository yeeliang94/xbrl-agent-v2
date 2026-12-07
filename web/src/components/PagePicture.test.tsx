import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockFetch } from "../test-utils";
import { PagePicture } from "./PagePicture";

afterEach(() => vi.unstubAllGlobals());

describe("Page picture", () => {
  it("shows the page once its picture loads", () => {
    render(<PagePicture runId={1} page={7} />);
    expect(screen.queryByRole("img")).toBeNull();
    const picture = screen.getByRole("img", { name: "Page 7", hidden: true });
    expect(picture).toHaveAttribute("src", "/api/runs/1/pages/7/image");
    fireEvent.load(picture);
    expect(screen.getByRole("img", { name: "Page 7" })).toBeVisible();
    expect(screen.getByText("Page 7")).toBeInTheDocument();
  });

  it("leaves nothing in its place when the run has no page picture", () => {
    const { container } = render(<PagePicture runId={1} page={7} />);
    fireEvent.error(screen.getByRole("img", { name: "Page 7", hidden: true }));
    expect(container).toBeEmptyDOMElement();
  });

  it("says quietly that there is no picture when the page is opened on its own", () => {
    render(<PagePicture runId={1} page={7} titled={false} />);
    fireEvent.error(screen.getByRole("img", { name: "Page 7" }));
    expect(screen.getByText("No page picture for this run.")).toBeInTheDocument();
  });

  it("turns to any page of the document and back to the source page", async () => {
    mockFetch({ "GET /api/runs/21/document": { body: { document: { page_count: 40 } } } });
    const { rerender } = render(<PagePicture runId={21} page={13} />);
    fireEvent.load(screen.getByRole("img", { name: "Page 13", hidden: true }));
    expect(await screen.findByText(/of 40/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByRole("img", { name: "Page 14" })).toHaveAttribute("src", "/api/runs/21/pages/14/image");
    fireEvent.click(screen.getByRole("button", { name: "Back to page 13" }));
    expect(screen.getByRole("img", { name: "Page 13" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Back to page/ })).toBeNull();

    const box = screen.getByRole("textbox", { name: "Page, 1 to 40" });
    fireEvent.change(box, { target: { value: "31" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(screen.getByRole("img", { name: "Page 31" })).toBeInTheDocument();
    // A page outside the document is not opened.
    fireEvent.change(box, { target: { value: "99" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(screen.getByRole("img", { name: "Page 31" })).toBeInTheDocument();
    expect(box).toHaveValue("31");

    // Another figure on the same source page brings the panel back to that page (pull request 3 review).
    rerender(<PagePicture runId={21} page={13} opened="a" />);
    fireEvent.load(screen.getByRole("img", { name: "Page 13", hidden: true }));
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByRole("img", { name: "Page 14" })).toBeInTheDocument();
    rerender(<PagePicture runId={21} page={13} opened="b" />);
    expect(screen.getByRole("img", { name: "Page 13", hidden: true })).toBeInTheDocument();
    // Another figure picked opens its own page.
    rerender(<PagePicture runId={21} page={5} />);
    expect(screen.getByRole("img", { name: "Page 5", hidden: true })).toBeInTheDocument();
  });

  it("stops at the first and the last page, and says when a page turned to has no picture", async () => {
    mockFetch({ "GET /api/runs/22/document": { body: { document: { page_count: 2 } } } });
    render(<PagePicture runId={22} page={1} />);
    fireEvent.load(screen.getByRole("img", { name: "Page 1", hidden: true }));
    expect(await screen.findByRole("button", { name: "Previous page" })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByRole("button", { name: "Next page" })).toHaveAttribute("aria-disabled", "true");
    fireEvent.error(screen.getByRole("img", { name: "Page 2" }));
    expect(screen.getByText("No picture of this page.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back to page 1" })).toBeInTheDocument();
  });
});
