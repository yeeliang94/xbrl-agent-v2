import { useEffect, useRef } from "react";
import type { RunDetail } from "../../api";

/**
 * Quiet background-tab title alert when a long-running XBRL run finishes, fails,
 * or pauses for a scope question while the user is in another browser tab.
 * Prefixes `document.title` until the user returns (`visibilitychange`).
 */
export function useRunAlerts(run: RunDetail | null, busy: boolean, waitingQuestion: boolean, baseTitle?: string): void {
  const prevBusy = useRef(busy);
  const prevQuestion = useRef(waitingQuestion);
  const prevStatus = useRef(run?.status);
  const savedTitle = useRef<string | null>(null);
  const activePrefix = useRef<string | null>(null);

  useEffect(() => {
    const clear = () => {
      if (!document.hidden && savedTitle.current !== null) {
        document.title = savedTitle.current;
        savedTitle.current = null;
        activePrefix.current = null;
      }
    };
    document.addEventListener("visibilitychange", clear);
    return () => {
      document.removeEventListener("visibilitychange", clear);
      if (savedTitle.current !== null) {
        document.title = savedTitle.current;
        savedTitle.current = null;
        activePrefix.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const becameQuestion = (!prevQuestion.current && waitingQuestion) || (prevStatus.current !== "needs_answer" && run?.status === "needs_answer");
    const answered = (prevQuestion.current || prevStatus.current === "needs_answer")
      && !waitingQuestion && run?.status !== "needs_answer";
    const finishedWork = prevBusy.current && !busy;
    prevBusy.current = busy;
    prevQuestion.current = waitingQuestion;
    prevStatus.current = run?.status;

    if (!run || !document.hidden) return;
    if (answered && busy) {
      if (savedTitle.current !== null) document.title = baseTitle ?? savedTitle.current;
      savedTitle.current = null;
      activePrefix.current = null;
    }
    if (becameQuestion || finishedWork) {
      if (becameQuestion || run.status === "needs_answer") {
        activePrefix.current = "Review required - ";
      } else if (run.status === "failed") {
        activePrefix.current = "Failed - ";
      } else if (run.status === "stopped") {
        activePrefix.current = "Stopped - ";
      } else {
        activePrefix.current = "In review - ";
      }
    }
    if (!activePrefix.current) return;

    if (baseTitle) {
      savedTitle.current = baseTitle;
    } else if (savedTitle.current === null) {
      savedTitle.current = document.title;
    }
    const desired = `${activePrefix.current}${savedTitle.current}`;
    if (document.title !== desired) {
      document.title = desired;
    }
  }, [run, busy, waitingQuestion, baseTitle]);
}
