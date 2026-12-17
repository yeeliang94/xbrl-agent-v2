import { createContext, useContext, useEffect, useRef, useState } from "react";
import { errorMessage, type CommentScope } from "../../api";
import { Button } from "../../components/Button";
import { Segmented } from "../../components/Segmented";
import { TextArea } from "../../components/TextArea";

const CHIPS = ["Recheck", "Wrong field", "Wrong sign", "Should be split"];
const SCOPES = [
  { value: "figure" as const, label: "Figure" },
  { value: "run" as const, label: "Run" },
  { value: "company" as const, label: "Company" },
];

export interface CommentBoxProps {
  /** Quick chips that add a short phrase: the figure chips, or a list of its own. */
  chips?: boolean | string[];
  /** Offer "Apply to: Figure, Run, Company". Only a figure or a line may carry it. */
  scoped?: boolean;
  focus?: boolean;
  /** A note's "Redo from source", left of Add comment. */
  onRedo?: () => Promise<void>;
  /** Optional sessionStorage key so an unsaved draft survives switching tabs. */
  draftKey?: string;
  onAdd: (text: string, scope: CommentScope) => Promise<void>;
}

interface CommentDraft {
  text: string;
  scope: CommentScope;
}

const VALID_SCOPES = new Set<CommentScope>(["figure", "run", "company"]);

function readDraft(key?: string): CommentDraft {
  if (!key) return { text: "", scope: "figure" };
  try {
    const raw = sessionStorage.getItem(key);
    if (!raw) return { text: "", scope: "figure" };
    try {
      const parsed: unknown = JSON.parse(raw);
      if (parsed && typeof parsed === "object" && typeof (parsed as CommentDraft).text === "string") {
        const rawScope = (parsed as CommentDraft).scope;
        return {
          text: (parsed as CommentDraft).text,
          scope: VALID_SCOPES.has(rawScope) ? rawScope : "figure",
        };
      }
    } catch {
      // Plain-text drafts from earlier sessions still load cleanly.
    }
    return { text: raw, scope: "figure" };
  } catch {
    return { text: "", scope: "figure" };
  }
}

function hasStoredDraft(key?: string): boolean {
  if (!key) return false;
  try {
    return sessionStorage.getItem(key) !== null;
  } catch {
    return false;
  }
}

function writeDraft(key: string | undefined, text: string, scope: CommentScope): void {
  if (!key) return;
  try {
    if (text || scope !== "figure") {
      sessionStorage.setItem(key, JSON.stringify({ text, scope }));
    } else {
      sessionStorage.removeItem(key);
    }
  } catch {
    // Ignore storage quota or private-mode errors.
  }
}

const DRAFT_PREFIX = "xbrl-comment:";

/** Signed-in user email so saved drafts never leak across accounts in a shared tab. */
export const DraftUser = createContext<string>("");

/** Remove every saved comment draft from this tab's sessionStorage (called on log out). */
export function clearCommentDrafts(): void {
  try {
    const keys: string[] = [];
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const k = sessionStorage.key(i);
      if (k && k.startsWith(DRAFT_PREFIX)) keys.push(k);
    }
    for (const k of keys) sessionStorage.removeItem(k);
  } catch {
    // Ignore storage errors.
  }
}

/** The box a person writes a comment for the agent in. */
export function CommentBox({ chips = false, scoped = false, focus = false, onRedo, draftKey, onAdd }: CommentBoxProps) {
  const user = useContext(DraftUser);
  const storageKey = draftKey ? (user ? `${DRAFT_PREFIX}u:${user}:${draftKey}` : draftKey) : undefined;
  const initial = readDraft(storageKey);
  const [text, setText] = useState(initial.text);
  const [scope, setScope] = useState<CommentScope>(initial.scope);
  const [error, setError] = useState("");
  const [pendingByKey, setPendingByKey] = useState<Record<string, number>>({});
  const activeKeyRef = useRef<string | undefined>(storageKey);
  activeKeyRef.current = storageKey;
  const revByKeyRef = useRef<Record<string, number>>({});
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const draft = readDraft(storageKey);
    setText(draft.text);
    setScope(draft.scope);
    setError("");
  }, [storageKey]);

  useEffect(() => {
    if (focus) box.current?.focus();
  }, [focus]);

  const adding = (pendingByKey[storageKey ?? ""] ?? 0) > 0;

  function bumpRev(key: string | undefined): void {
    const bucket = key ?? "";
    revByKeyRef.current[bucket] = (revByKeyRef.current[bucket] ?? 0) + 1;
  }

  function chip(word: string) {
    const next = text.trim() ? `${text.trim()}. ${word}` : word;
    bumpRev(storageKey);
    setText(next);
    writeDraft(storageKey, next, scope);
    box.current?.focus();
  }

  async function run(key: string | undefined, work: () => Promise<void>) {
    const bucket = key ?? "";
    setPendingByKey((old) => ({ ...old, [bucket]: (old[bucket] ?? 0) + 1 }));
    if (activeKeyRef.current === key) setError("");
    try {
      await work();
    } catch (failure) {
      if (activeKeyRef.current === key) setError(errorMessage(failure));
    } finally {
      setPendingByKey((old) => {
        const next = (old[bucket] ?? 1) - 1;
        if (next > 0) return { ...old, [bucket]: next };
        const copy = { ...old };
        delete copy[bucket];
        return copy;
      });
    }
  }

  function add() {
    const trimmed = text.trim();
    if (!trimmed) return;
    const submittedKey = storageKey;
    const submittedBucket = submittedKey ?? "";
    const submittedRev = revByKeyRef.current[submittedBucket] ?? 0;
    const submittedRawText = text;
    const submittedRawScope = scope;
    const submittedScope = scoped ? scope : "figure";
    void run(submittedKey, async () => {
      await onAdd(trimmed, submittedScope);
      // Clear only when the person has not edited this draft while the save was in flight.
      const revUnchanged = (revByKeyRef.current[submittedBucket] ?? 0) === submittedRev;
      const stored = readDraft(submittedKey);
      const draftUnchanged = !hasStoredDraft(submittedKey) || (stored.text === submittedRawText && stored.scope === submittedRawScope);
      if (revUnchanged && draftUnchanged) {
        writeDraft(submittedKey, "", "figure");
        if (activeKeyRef.current === submittedKey) {
          setText("");
          setScope("figure");
        }
      }
    });
  }

  return (
    <>
      {chips && (
        <div className="chips">
          {(chips === true ? CHIPS : chips).map((word) => (
            <Button key={word} size="small" onClick={() => chip(word)}>
              {word}
            </Button>
          ))}
        </div>
      )}
      <TextArea
        ref={box}
        aria-label="Comment for the agent"
        placeholder="Comment for the agent"
        value={text}
        onChange={(e) => {
          const next = e.target.value;
          bumpRev(storageKey);
          setText(next);
          writeDraft(storageKey, next, scope);
        }}
        onKeyDown={(e) => {
          if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && text.trim() && !adding) {
            e.preventDefault();
            add();
          }
        }}
      />
      {scoped && (
        <div className="frow">
          <span>Apply to</span>
          <Segmented
            label="Apply to"
            options={SCOPES}
            value={scope}
            onChange={(nextScope) => {
              bumpRev(storageKey);
              setScope(nextScope);
              writeDraft(storageKey, text, nextScope);
            }}
          />
        </div>
      )}
      <div className="bar">
        {onRedo && (
          <Button disabled={adding} onClick={() => run(storageKey, onRedo)}>
            Redo from source
          </Button>
        )}
        {error && (
          <span className="error" role="alert">
            {error}
          </span>
        )}
        <span className="spacer" />
        <Button disabled={!text.trim() || adding} onClick={add}>
          Add comment
        </Button>
      </div>
    </>
  );
}
