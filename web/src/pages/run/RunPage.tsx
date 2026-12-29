import { useEffect, useMemo, useState } from "react";
import { forgetSaved, saving, useSaving } from "../../saving";
import { swap } from "../../swap";
import { ApiError, api, errorMessage, type AlikeLine, type User } from "../../api";
import { Button } from "../../components/Button";
import { QuestionCard } from "../../components/QuestionCard";
import { PageDialog } from "../../components/PagePicture";
import { Failure } from "../../components/Failure";
import { Status } from "../../components/Status";
import { ActivityTab } from "./ActivityTab";
import { CostFold } from "./CostFold";
import { RedoDialog } from "./RedoDialog";
import { navigate, usePageTitle } from "../../router";
import { statementName } from "../setup/setupModel";
import { ChecksView } from "./ChecksView";
import { CompareNoteSide } from "./CompareNoteSide";
import { CompareView } from "./CompareView";
import { GuidanceView } from "./GuidanceView";
import { CommentsTab, liveComments, notesAgentComments } from "./CommentsTab";
import { NeedsYouTab, openOptions } from "./NeedsYouTab";
import { noteGroups, NOT_PLACED } from "./noteList";
import { NoteSide } from "./NoteSide";
import { NoteWork } from "./NoteWork";
import { PlacementMap } from "./PlacementMap";
import { emptyMandatory, flagsOf, needsLook, placeFields } from "./placementModel";
import { PlacementSide } from "./PlacementSide";
import { usePlacement } from "./usePlacement";
import { RunState } from "./RunState";
import { RunNav, type Section } from "./RunNav";
import { isReport, reportCount } from "./reportModel";
import { ReportSide } from "./ReportSide";
import { ReportWork } from "./ReportView";
import { useReports } from "./useReports";
import type { Layouts } from "../setup/setupModel";
import { changedCells, extractionFailed, isBusy, isExtracting } from "./runModel";
import { SidePanel } from "./SidePanel";
import { SourceTab } from "./SourceTab";
import { useSidePanel } from "../../components/Splitter";
import { StatementGrid } from "./StatementGrid";
import { EDIT_CONFLICT } from "./FigureTable";
import { TracesDialog } from "./TracesDialog";
import { FillDialog } from "./FillDialog";
import { saveFigure, updatedToast } from "./figureEdit";
import { useToast } from "../../components/Toast";
import { queueIndex, queueOf, ReviewQueue } from "./ReviewQueue";
import { RunAction } from "./RunAction";
import { isStatement, useRunScreen, useRunScreenSync } from "./useRunScreen";
import { useNoteData } from "./useNoteData";
import { useRunAlerts } from "./useRunAlerts";
import { useRunData } from "./useRunData";
import { sheetsNavOf } from "./sheets";
import "./RunPage.css";

/** The run screen: the whole life of a run after setup, from extraction to review and correction. */
export function RunPage({ runId, view = null }: { runId: number; user: User; view?: string | null }) {
  const split = useSidePanel("run-side", "--run-side-w", "--run-side-min-w");
  const toast = useToast();
  const screen = useRunScreen();
  const { why, arrival, section, setOrder, sheet, shownOrder, openSheet, filter, setFilter, selection, tab, setTab, pickTab, firstComment, noteView, noteSel, reportField, setReportField, mapNote, reportText, setReportText, compareNote, setCompareNote } = screen;
  const { openSection, showNote, openMap, pickOnMap, selectNote, select, open, clear, openCheck } = screen;
  const [traces, setTraces] = useState(false);
  // A save by the person: "Saving", then "Saved" with the time, quietly in the page header.
  const saved = useSaving();
  useEffect(() => forgetSaved, [runId]);
  const [filling, setFilling] = useState(false);
  const [redoAsked, setRedoAsked] = useState(false);
  const [page, setPage] = useState<number | null>(null);
  const [acting, setActing] = useState(false);
  const [actionError, setActionError] = useState("");
  const [askError, setAskError] = useState("");
  const code = isStatement(section) ? section : null;
  const data = useRunData(runId, code, shownOrder);
  const { run, statements, statement, checks, needs, comments, rounds, report, events, question, questions } = data;
  const layouts = useMemo(
    () => Object.fromEntries((run?.statements ?? []).map((s) => [s.statement, s.layout])) as Layouts,
    [run?.statements],
  );
  const reports = useReports(runId, events);
  const notes = useNoteData(runId, noteView?.kind === "note" ? noteView.id : null, events, data.refresh, `${run?.standard ?? ""}|${run?.level ?? ""}`);
  const mapFields = useMemo(() => placeFields(notes.fields), [notes.fields]);
  // The map's flags are worked out once per notes list, not on every poll of the run.
  const mapFlags = useMemo(() => flagsOf(notes.notes, mapFields), [notes.notes, mapFields]);
  const mapMissing = useMemo(() => {
    const leftEmpty = new Set(notes.reports.filter((r) => r.kind === "missing_mandatory_field" && r.status === "settled" && r.node_uuid).map((r) => r.node_uuid!));
    return emptyMandatory(mapFields, notes.notes, leftEmpty);
  }, [mapFields, notes.notes, notes.reports]);
  const mapLook = [...mapFlags.values()].filter(needsLook).length + mapMissing.length;
  const placement = usePlacement(runId, notes, data.refresh);

  const busy = run !== null && isBusy(run);
  const extracting = run !== null && isExtracting(run);
  const lastRound = rounds[rounds.length - 1];
  const roundWorking = run?.status === "correcting" && lastRound !== undefined && (lastRound.status === "sent" || lastRound.status === "working");
  const changed = changedCells(report);

  // An address naming a sheet the statement does not have opens its main sheet.
  const sheetCount = statement?.statement === code ? statement?.sheets?.length ?? 0 : 0;
  useEffect(() => {
    if (sheet > 0 && sheetCount > 0 && sheet >= sheetCount) openSheet(0);
  }, [sheet, sheetCount]);

  // The browser tab names the screen and the run.
  const screenName = section === null ? "" : isStatement(section) ? statementName(section, layouts[section]) : section === "notes" ? notes.notes.find((n) => noteView?.kind === "note" && n.id === noteView.id)?.title ?? "Notes" : isReport(section) ? reports.data?.reports.find((r) => r.report === section)?.name ?? "" : ({ checks: "Checks", guidance: "Guidance", compare: "Compare", placement: "Placement map" } as Record<string, string>)[section] ?? "";
  useRunScreenSync(screen, { runId, run, statements, statement, view });
  // The browser tab names the screen and the run.
  const pageTitle = [screenName, run?.company ?? run?.filename, "XBRL Agent"].filter(Boolean).join(" - ");
  usePageTitle(screenName, run?.company ?? run?.filename);
  useRunAlerts(run, busy, Boolean(question), pageTitle);

  // A run whose reading a person stopped has no run screen yet: reading is tried again from the setup page.
  const readStopped = run?.status === "stopped" && (run.stages ?? []).some((s) => s.name === "read" && s.status === "stopped");
  useEffect(() => {
    if (readStopped) navigate({ name: "setup", runId });
  }, [readStopped, runId]);
  // The statement the agent is filling again, and the figures a person chose to keep through it.
  const redoOf = run?.redo ?? null;
  const redoing = extracting && redoOf !== null;
  const keptFigures = useMemo(() => new Set(redoOf?.kept ?? []), [redoOf]);

  async function act(work: () => Promise<unknown>) {
    setActing(true);
    setActionError("");
    try {
      await work();
      await data.refresh();
    } catch (failure) {
      setActionError(errorMessage(failure));
    } finally {
      setActing(false);
    }
  }

  if (!run) {
    return (
      <>
        <div className="page-header">
          <h1>{data.error ? "Run not opened" : "Loading run"}</h1>
        </div>
        {data.error && (
          <p className="error" role="alert">
            {data.error}
          </p>
        )}
      </>
    );
  }

  const live = liveComments(comments);
  const fromAgents = notesAgentComments(comments);
  const open_ = live.filter((c) => c.status === "open").length;
  // Accept all takes exactly what the server says it would accept now.
  const answered = data.acceptAll.comment_ids.length;
  const failed = extractionFailed(run);
  const extractStage = [...(run.stages ?? [])].reverse().find((stage) => stage.name === "extract");
  // A person stopped extraction: the run is "stopped" (no figures) or in review with its stage stopped.
  const stopped = run.status === "stopped" || (run.status === "in_review" && extractStage?.status === "stopped");
  const retry = () => act(() => api.retryExtraction(runId));
  // The figures finished but the notes or reports agent failed or was stopped: the server can start it again.
  const agentStopped = run.status === "in_review" && (run.stages ?? []).some((s) => (s.name === "notes" || s.name === "reports") && (s.status === "failed" || s.status === "stopped"));

  // Extraction stopped to ask a scope question: the card waits above the grid.
  const asking = question !== null && question.status === "open";
  async function answer(reply: { choice: number } | { text: string }) {
    if (!question) return;
    setActing(true);
    setAskError("");
    try {
      await api.answerQuestion(runId, question.id, reply);
      await data.refresh();
    } catch (failure) {
      setAskError(errorMessage(failure));
    } finally {
      setActing(false);
    }
  }

  const action = <RunAction runId={runId} run={run} busy={busy} failed={failed} working={roundWorking ? lastRound : null} unsent={open_} answered={answered} acting={acting} act={act} onRetry={retry} onFill={() => setFilling(true)} />;

  const counts: Partial<Record<Section, number>> = {};
  if (!extracting) {
    for (const item of queueOf(needs?.items)) {
      if (item.statement && item.statement !== "NOTES") counts[item.statement] = (counts[item.statement] ?? 0) + 1;
    }
    for (const c of live) if (c.target.statement && c.target.statement !== "NOTES") counts[c.target.statement] = (counts[c.target.statement] ?? 0) + 1;
    counts.checks = checks.filter((c) => c.status === "failed").length;
    for (const r of reports.data?.reports ?? []) counts[r.report] = reportCount(r);
  }
  const sheetsNav = code && statement?.statement === code ? sheetsNavOf(statement, extracting ? [] : needs?.items ?? [], extracting ? [] : live, sheet, openSheet) : null;
  // The notes list, by template; the open note's template is the one its field belongs to.
  const groups = noteGroups(notes.fields, notes.notes, notes.reports, comments);
  screen.loaded.current = { statements, statement, busy, groups };
  const notesStage = [...(run.stages ?? [])].reverse().find((stage) => stage.name === "notes");
  const notesWorking = notesStage !== undefined && !["done", "failed", "stopped"].includes(notesStage.status);
  const openSummary = noteView?.kind === "note" ? notes.notes.find((n) => n.id === noteView.id) : undefined;
  const openTemplate =
    section !== "notes" || !noteView
      ? null
      : noteView.kind === "template"
        ? noteView.templateId
        : noteView.kind === "missing"
          ? notes.reports.find((r) => r.id === noteView.id)?.template_id ?? null
          : openSummary
            ? (openSummary.field ? openSummary.template_id : NOT_PLACED)
            : null;
  const notesNav = {
    groups: extracting ? groups.map((g) => ({ ...g, count: 0, items: g.items.map((i) => ({ ...i, count: 0 })) })) : groups,
    template: openTemplate,
    open: section === "notes" && noteView && noteView.kind !== "template" ? noteView : null,
    working: notesWorking,
    onTemplate: (g: (typeof groups)[number]) => swap(() => screen.openTemplate(g)),
    onItem: (item: (typeof groups)[number]["items"][number]) => swap(() => showNote({ kind: item.kind, id: item.id })),
    map: { on: section === "placement", count: extracting ? 0 : mapLook, onOpen: () => swap(openMap) },
  };

  const openReport = isReport(section) ? reports.data?.reports.find((r) => r.report === section) ?? null : null;
  const openField = openReport?.fields.find((f) => f.field_id === reportField) ?? null;
  const reportsStage = reports.data?.stage;
  const reportsWorking = reportsStage != null && !["done", "failed", "stopped"].includes(reportsStage.status);

  // One figures agent fills all of an entity's statements at once: each of them is in progress.
  const working: Section[] = run.working_on_all;
  const shownTab = tab ?? "needs";

  let body = null;
  // The alike lines on screen are accepted at once, with Undo in the toast (docs/design.md, "Undo for small things").
  const acceptAlike = (shown: AlikeLine[]) =>
    act(async () => {
      const { accepted } = await api.acceptAlike(runId, Object.assign({}, ...shown.map((line) => line.revisions)));
      const count = shown.filter((line) => line.figure_ids.some((id) => id in accepted)).length;
      if (!count) return toast({ text: "Nothing accepted, because these lines have changed. Check them again." });
      const lines = `${count} ${count === 1 ? "line" : "lines"}`;
      toast({
        text: `${lines} accepted.`,
        undo: async () => {
          try {
            await api.undoAcceptAlike(runId, Object.values(accepted));
            await data.refresh();
            toast({ text: `${lines} back for review.` });
          } catch (failure) {
            toast({ text: errorMessage(failure) });
          }
        },
      });
    });
  // On the Checks page the failed checks are listed already, so Needs you keeps only the rest.
  const sideNeeds = section === "checks" && needs ? { ...needs, items: needs.items.filter((i) => i.kind !== "failed_check") } : needs;
  // The figure or note open from For review, and its place in that list.
  const queue = extracting ? [] : queueOf(sideNeeds?.items);
  const at = queueIndex(queue, section === "notes" ? null : selection, section === "notes" ? noteView : null, screen.opened);
  // A line's two years are one question: Right on either answers both.
  const together = queue.flatMap((i) => (i.figure_ids && i.figure_ids.length > 1 ? [i.figure_ids] : []));
  // Right on a figure in the list opens the next one (or the one before, at the end of the list).
  const onConfirmed = () => {
    const next = at >= 0 ? queue[at + 1] ?? queue[at - 1] : undefined;
    if (next) open(next, openOptions(next));
  };

  if (shownTab === "needs") {
    body = <NeedsYouTab needs={sideNeeds} extracting={extracting} busy={busy} onOpen={open} onAcceptAlike={acceptAlike} others={(sideNeeds?.items.length ?? 0) < (needs?.items.length ?? 0)} onClear={clear} />;
  } else if (shownTab === "comments") {
    body = <CommentsTab runId={runId} comments={comments} rounds={rounds} report={report} working={roundWorking} onOpen={open} onChanged={data.refresh} layouts={layouts} first={firstComment} />;
  } else if (shownTab === "activity") {
    body = (
      <>
        <ActivityTab events={events} busy={busy} stages={run.stages} waiting={asking} questions={questions} onPage={setPage} />
        {!busy && events.length > 0 && <CostFold runId={runId} />}
      </>
    );
  } else if (isReport(section)) {
    body = <ReportSide runId={runId} field={openField} busy={busy} onOpenText={() => setReportText(true)} onChanged={async () => void (await Promise.all([reports.reload(), data.refresh()]))} />;
  } else if (section === "compare") {
    body = compareNote && <CompareNoteSide runId={runId} note={compareNote} onClose={() => setCompareNote(null)} onOpenNote={(id) => showNote({ kind: "note", id })} />;
  } else if (section === "placement") {
    body = <PlacementSide note={notes.notes.find((n) => n.id === mapNote) ?? null} notes={notes.notes} fields={mapFields} placement={placement} busy={busy} working={notesWorking} onOpenNote={(id) => showNote({ kind: "note", id })} />;
  } else if (section === "notes" && noteView) {
    body = <NoteSide runId={runId} data={notes} view={noteView} sel={noteSel} onSelect={selectNote} together={together} comments={comments} busy={busy} working={notesWorking} onChanged={data.refresh} onOpenNote={(id) => showNote({ kind: "note", id })} />;
  } else if (statement && code) {
    body = <SourceTab runId={runId} statement={statement} selection={selection} why={why} comments={comments} busy={busy} changed={changed} onSelect={select} onChanged={data.refresh} onConfirmed={onConfirmed} together={together} sheet={sheet} onSheet={(i) => openSheet(i, true)} />;
  }
  if (shownTab !== "needs" && shownTab !== "comments" && shownTab !== "activity" && at >= 0 && body) {
    body = (
      <>
        <ReviewQueue queue={queue} at={at} onOpen={open} />
        {body}
      </>
    );
  }

  return (
    <>
      <RunNav statements={statements} layouts={layouts} section={section} counts={counts} working={working} onSection={(next) => swap(() => openSection(next))} notes={notesNav} reports={reports.data?.reports ?? []} reportsWorking={reportsWorking} sheets={sheetsNav} />
      <div className="page-header">
        <h1>{run.company ?? run.filename ?? ""}</h1>
        <RunState run={run} events={events} asking={asking} />
        <span className="spacer" />
        {actionError && (
          <span className="error" role="alert">
            {actionError}
          </span>
        )}
        {saved && (
          <span className="meta mono" role="status">
            {saved}
          </span>
        )}
        <Button variant="quiet" onClick={() => setTraces(true)}>
          Download run log
        </Button>
        {agentStopped && !busy && (
          <Button disabled={acting} onClick={retry}>
            Try again
          </Button>
        )}
        {action}
      </div>
      <div className="run-cols" ref={split.ref} style={split.style}>
        {split.splitter}
        <section className="panel work">
          {asking && question && (
            <div className="ask">
              <QuestionCard
                key={question.id}
                inset
                disabled={acting}
                question={question.question}
                evidence={question.evidence.map((e) => ({ text: e.text, pages: [e.page] }))}
                choices={question.choices}
                onChoose={(choice) => answer({ choice })}
                onOther={(text) => answer({ text })}
                onPage={setPage}
              />
              {askError && (
                <p className="error" role="alert">
                  {askError}
                </p>
              )}
            </div>
          )}
          {failed && (
            <div className="work-failure">
              <Failure label="Extraction failed">{run.failure?.sentence ?? extractStage?.error ?? "Extraction stopped."}</Failure>
            </div>
          )}
          {stopped && (
            <div className="work-failure">
              <div className="bar">
                <Status kind="neutral">{redoOf ? "Redo stopped" : "Extraction stopped"}</Status>
                {run.status === "in_review" && (
                  <Button size="small" disabled={acting} onClick={retry}>
                    Try again
                  </Button>
                )}
              </div>
              {extractStage?.error && <p>{extractStage.error}</p>}
            </div>
          )}
          {data.error && (
            <p className="work-failure error" role="alert">
              {data.error}
            </p>
          )}
          {notes.error && !(section === "notes" && noteView?.kind === "note" && notes.note?.id === noteView.id) && (
            <p className="work-failure error" role="alert">
              {notes.error}
            </p>
          )}
          {isReport(section) ? (
            <ReportWork
              report={openReport}
              field={openField}
              text={reportText}
              error={reports.error}
              stage={reports.data?.stage ?? null}
              onBack={() => setReportText(false)}
              onSelect={(id) => {
                setReportField(id);
                setTab("source");
              }}
            />
          ) : section === "placement" ? (
            <PlacementMap notes={notes.notes} fields={mapFields} flags={mapFlags} missing={mapMissing} selected={mapNote} onSelect={pickOnMap} placement={placement} busy={busy} working={notesWorking} />
          ) : section === "notes" && noteView ? (
            <NoteWork
              runId={runId}
              data={notes}
              view={noteView}
              sel={noteSel}
              onSelect={selectNote}
              busy={busy}
              working={notesWorking}
              comments={comments}
              onOpenNote={(id) => showNote({ kind: "note", id })}
            />
          ) : section === "guidance" ? (
            <GuidanceView runId={runId} />
          ) : section === "compare" ? (
            <CompareView
              runId={runId}
              layouts={layouts}
              onOpen={open}
              note={compareNote}
              onNote={(next) => {
                setCompareNote(next);
                if (next) setTab("source");
              }}
            />
          ) : section === "checks" ? (
            <ChecksView checks={checks} group={run.level === "Group"} busy={extracting} onOpen={openCheck} />
          ) : (
            <StatementGrid
              statement={statement}
              order={shownOrder}
              sheet={sheet}
              filter={filter}
              onOrder={setOrder}
              onFilter={setFilter}
              comments={comments}
              changed={changed}
              selection={selection}
              arrival={arrival}
              onSelect={select}
              onClear={clear}
              busy={busy}
              working={code !== null && working.includes(code)}
              onRedo={code && (busy || run.status === "in_review") ? () => setRedoAsked(true) : undefined}
              redoing={redoing && redoOf?.statement === code}
              kept={keptFigures}
              onEdit={async (row, column, value) => {
                try {
                  const saved = await saving(() => saveFigure(runId, statement!, row, column, value));
                  if (saved) {
                    await data.refresh();
                    toast(updatedToast(runId, saved, data.refresh, toast));
                  }
                  return null;
                } catch (failure) {
                  if (failure instanceof ApiError && failure.status === 409) {
                    await data.refresh();
                    toast({ text: errorMessage(failure) });
                    return EDIT_CONFLICT;
                  }
                  return errorMessage(failure);
                }
              }}
            />
          )}
        </section>
        <SidePanel tab={shownTab} counts={{ needs: queue.length, comments: live.length + fromAgents.length }} onTab={pickTab}>
          {body}
        </SidePanel>
      </div>
      <TracesDialog runId={runId} open={traces} onClose={() => setTraces(false)} />
      <FillDialog runId={runId} open={filling} waiting={needs && queueOf(needs.items).length} empty={notes.loaded ? mapMissing.length : null} onClose={() => setFilling(false)} />
      {code && <RedoDialog runId={runId} statement={code} name={statementName(code, layouts[code])} open={redoAsked} onClose={() => setRedoAsked(false)} onStarted={data.refresh} />}
      <PageDialog runId={runId} page={page} onClose={() => setPage(null)} />
    </>
  );
}
