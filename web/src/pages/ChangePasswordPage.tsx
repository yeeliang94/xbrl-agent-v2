import { useState, type FormEvent } from "react";
import { api, errorMessage, type User } from "../api";
import { Button } from "../components/Button";
import { TextInput } from "../components/TextInput";
import { AuthLayout } from "./AuthLayout";

export function ChangePasswordPage({ onChanged, onLogout }: { onChanged: (user: User) => void; onLogout: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState("");
  /** Which fields the error is about: the two new ones when they differ, else all three. */
  const [badFields, setBadFields] = useState<"new" | "all">("all");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (next !== repeat) {
      setBadFields("new");
      setError("The new passwords do not match.");
      return;
    }
    setBusy(true);
    setError("");
    setBadFields("all");
    try {
      await api.changePassword(current, next);
      onChanged(await api.me());
    } catch (failure) {
      setError(errorMessage(failure));
      setBusy(false);
    }
  }

  const mark = (field: "current" | "new") =>
    error && (badFields === "all" || field === "new") ? { "aria-invalid": true, "aria-describedby": "password-error" } : {};

  return (
    <AuthLayout title="Change password" onSubmit={submit}>
      <label className="field">
        <span>Current password</span>
        <TextInput type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} {...mark("current")} autoFocus />
      </label>
      <label className="field">
        <span>New password</span>
        <TextInput type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} {...mark("new")} />
      </label>
      <label className="field">
        <span>Repeat new password</span>
        <TextInput type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} {...mark("new")} />
      </label>
      {error && (
        <p className="error" role="alert" id="password-error">
          {error}
        </p>
      )}
      <Button
        type="submit"
        variant="primary"
        disabled={busy || !current || !next || !repeat}
        why={!current || !next || !repeat ? "Fill in all three password fields first." : undefined}
      >
        Change password
      </Button>
      <Button variant="quiet" onClick={onLogout}>
        Log out
      </Button>
    </AuthLayout>
  );
}
