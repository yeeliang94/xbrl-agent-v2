import { useEffect, useState } from "react";
import { api, type SourceKind } from "../api";
import { Button } from "./Button";
import { Dialog } from "./Dialog";
import { Icon, IconButton } from "./IconButton";
import { TextInput } from "./TextInput";
import "./PagePicture.css";

/** The line above a reading-copy page: its numbers are its own (go-live plan C6). */
export function copyLine(kind: SourceKind | undefined): string {
  if (kind === "word") return "Reading copy made from the Word file. Page numbers differ from the printed report.";
  if (kind === "excel") return "Reading copy made from the Excel workbook. Page numbers are its own.";
  return "";
}

/** How many pages the run's document has: asked once per run, and null until known or when it cannot be. */
const counts = new Map<number, Promise<number | null>>();
function usePageCount(runId: number, wanted: boolean): number | null {
  const [count, setCount] = useState<{ runId: number; count: number | null } | null>(null);
  useEffect(() => {
    if (!wanted) return;
    let live = true;
    if (!counts.has(runId)) counts.set(runId, api.document(runId).then((d) => d.page_count || null, () => null));
    counts.get(runId)!.then((n) => live && setCount({ runId, count: n }));
    return () => {
      live = false;
    };
  }, [runId, wanted]);
  return count?.runId === runId ? count.count : null;
}

/** The page number box: a page is opened on Enter or when the box loses the keyboard. */
function PageBox({ page, last, onGo }: { page: number; last: number; onGo: (page: number) => void }) {
  const [text, setText] = useState(String(page));
  useEffect(() => setText(String(page)), [page]);
  function go() {
    const wanted = Number.parseInt(text, 10);
    if (Number.isInteger(wanted) && wanted >= 1 && wanted <= last) onGo(wanted);
    else setText(String(page));
  }
  return (
    <TextInput
      className="pg-box"
      inputMode="numeric"
      aria-label={`Page, 1 to ${last}`}
      value={text}
      onChange={(event) => setText(event.target.value.replace(/\D/g, ""))}
      onKeyDown={(event) => {
        if (event.key === "Enter") go();
        if (event.key === "Escape") setText(String(page));
      }}
      onBlur={go}
    />
  );
}

/** A page of the run's document, drawn upright by the server. In the side panel the page shows only once
 * its picture has loaded, so a run with no pictures leaves no empty frame; a page opened on its own (the
 * dialog) says quietly that there is none. A page of a reading copy (`kind` word or excel) says so.
 *
 * In the side panel (`titled`) a person can turn to any other page of the document, to check a figure
 * against another part of the report, and come back to the source page with one click. Picking another
 * figure opens that figure's page (owner, 1 December 2026), even on the same page: `opened` names what was
 * picked, and a new one brings the panel back to its page. */
export function PagePicture({ runId, page, titled = true, kind, opened }: { runId: number; page: number | null; titled?: boolean; kind?: SourceKind; opened?: string }) {
  const [shown, setShown] = useState(page);
  const [state, setState] = useState<"loading" | "shown" | "missing">("loading");
  // Whether the panel has drawn a page for this source page yet: until then it stays hidden.
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    setShown(page);
    setSeen(false);
  }, [runId, page, opened]);
  useEffect(() => setState("loading"), [runId, shown]);
  const last = usePageCount(runId, titled && page !== null);
  // The source page with no picture means the run has none: nothing is drawn. Another page with no picture
  // says so, and the way back stays.
  const away = shown !== page;
  if (page === null || shown === null || (titled && state === "missing" && !away && !seen)) return null;
  const turn = (to: number) => setShown(to);
  return (
    <div className="pgwrap" hidden={titled && state === "loading" && !away && !seen ? true : undefined}>
      {titled && (
        <div className="pgh">
          {last ? (
            <span className="pg-at">
              Page <PageBox page={shown} last={last} onGo={turn} /> of {last}
            </span>
          ) : (
            <span>Page {shown}</span>
          )}
          <span className="spacer" />
          {away && (
            <Button variant="quiet" size="small" onClick={() => turn(page)}>
              Back to page {page}
            </Button>
          )}
          {last !== null && (
            <>
              <IconButton label="Previous page" disabled={shown <= 1} onClick={() => turn(shown - 1)}>
                <Icon name="previous" />
              </IconButton>
              <IconButton label="Next page" disabled={shown >= last} onClick={() => turn(shown + 1)}>
                <Icon name="next" />
              </IconButton>
            </>
          )}
        </div>
      )}
      {copyLine(kind) && <p className="copy">{copyLine(kind)}</p>}
      {state === "missing" ? (
        <p className="meta">{away || seen ? "No picture of this page." : "No page picture for this run."}</p>
      ) : (
        <img className="page-picture" src={api.pageImage(runId, shown)} alt={`Page ${shown}`} onLoad={() => {
            setState("shown");
            setSeen(true);
          }} onError={() => setState("missing")} />
      )}
    </div>
  );
}

/** A page opened from a link: an evidence line or an activity step. */
export function PageDialog({ runId, page, onClose }: { runId: number; page: number | null; onClose: () => void }) {
  return (
    <Dialog open={page !== null} title={`Page ${page ?? ""}`} wide onClose={onClose} actions={<Button onClick={onClose}>Close</Button>}>
      <PagePicture runId={runId} page={page} titled={false} />
    </Dialog>
  );
}
