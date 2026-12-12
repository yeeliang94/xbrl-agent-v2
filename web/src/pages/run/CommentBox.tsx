import { useEffect, useRef, useState } from "react";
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

function readDraft(key?: string): string {
  if (!key) return "";
  try {
    return sessionStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function writeDraft(key: string | undefined, value: string): void {
  if (!key) return;
  try {
    if (value) sessionStorage.setItem(key, value);
    else sessionStorage.removeItem(key);
  } catch {
    // Ignore storage quota or private-mode errors.
  }
}

/** The box a person writes a comment for the agent in. */
export function CommentBox({ chips = false, scoped = false, focus = false, onRedo, draftKey, onAdd }: CommentBoxProps) {
  const [text, setText] = useState(() => readDraft(draftKey));
  const [scope, setScope] = useState<CommentScope>("figure");
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    setText(readDraft(draftKey));
  }, [draftKey]);

  useEffect(() => {
    writeDraft(draftKey, text);
  }, [draftKey, text]);

  useEffect(() => {
    if (focus) box.current?.focus();
  }, [focus]);

  function chip(word: string) {
    setText((old) => (old.trim() ? `${old.trim()}. ${word}` : word));
    box.current?.focus();
  }

  async function run(work: () => Promise<void>) {
    setAdding(true);
    setError("");
    try {
      await work();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setAdding(false);
    }
  }

  function add() {
    if (!text.trim()) return;
    void run(async () => {
      await onAdd(text.trim(), scoped ? scope : "figure");
      // Clear persisted draft synchronously before parent callbacks unmount this box.
      writeDraft(draftKey, "");
      setText("");
      setScope("figure");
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
        onChange={(e) => setText(e.target.value)}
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
          <Segmented label="Apply to" options={SCOPES} value={scope} onChange={setScope} />
        </div>
      )}
      <div className="bar">
        {onRedo && (
          <Button disabled={adding} onClick={() => run(onRedo)}>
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
