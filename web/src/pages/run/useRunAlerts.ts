import { useEffect, useRef } from "react";
import type { RunDetail } from "../../api";

/**
 * Quiet background-tab title alert when a long-running XBRL run finishes, fails,
 * or pauses for a scope question while the user is in another browser tab.
 * Prefixes `document.title` until the user returns (`visibilitychange`).
 */
export function useRunAlerts(run: RunDetail | null, busy: boolean, waitingQuestion: boolean): void {
  const prevBusy = useRef(busy);
  const prevQuestion = useRef(waitingQuestion);
  const savedTitle = useRef<string | null>(null);

  useEffect(() => {
    const clear = () => {
      if (!document.hidden && savedTitle.current !== null) {
        document.title = savedTitle.current;
        savedTitle.current = null;
      }
    };
    document.addEventListener("visibilitychange", clear);
    return () => {
      document.removeEventListener("visibilitychange", clear);
      if (savedTitle.current !== null) {
        document.title = savedTitle.current;
        savedTitle.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const becameQuestion = !prevQuestion.current && waitingQuestion;
    const finishedWork = prevBusy.current && !busy;
    prevBusy.current = busy;
    prevQuestion.current = waitingQuestion;

    if (!run || !document.hidden) return;
    if (!becameQuestion && !finishedWork) return;

    let prefix = "";
    if (becameQuestion || run.status === "needs_answer") {
      prefix = "Review required - ";
    } else if (run.status === "failed") {
      prefix = "Failed - ";
    } else if (run.status === "stopped") {
      prefix = "Stopped - ";
    } else {
      prefix = "In review - ";
    }

    if (savedTitle.current === null) {
      savedTitle.current = document.title;
    }
    if (!document.title.startsWith(prefix)) {
      document.title = `${prefix}${savedTitle.current}`;
    }
  }, [run, busy, waitingQuestion]);
}
