import { useState, type FormEvent } from "react";
import { api, errorMessage, type User } from "../../api";
import { Button } from "../../components/Button";
import { Panel } from "../../components/Panel";
import { Status } from "../../components/Status";
import { TextInput } from "../../components/TextInput";
import { useFirmAccountOn } from "../../firmAccount";
import { roleName, roleOf } from "./words";

/** Who is signed in, and a change of their own password for someone who can use one. For everyone. */
export function AccountTab({ user }: { user: User }) {
  const firmOn = useFirmAccountOn();
  const usesPassword = user.has_password && (!firmOn || user.is_admin);
  return (
    <>
      <Panel title="Profile">
        <div className="line">
          <span>Email</span>
          <span className="ctl">{user.email}</span>
        </div>
        <div className="line">
          <span>Role</span>
          <span className="ctl">{roleName(roleOf(user))}</span>
        </div>
        {firmOn && (
          <div className="line">
            <span>Log in with</span>
            <span className="ctl">{usesPassword ? "Firm account or password" : "Firm account"}</span>
          </div>
        )}
      </Panel>
      {usesPassword && <PasswordPanel />}
    </>
  );
}

function PasswordPanel() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState("");
  /** Which fields the error is about: the two new ones when they differ, else all three. */
  const [badFields, setBadFields] = useState<"new" | "all">("all");
  const [changed, setChanged] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setChanged(false);
    if (next !== repeat) {
      setBadFields("new");
      setError("The two new passwords do not match.");
      return;
    }
    setBusy(true);
    setError("");
    setBadFields("all");
    try {
      await api.changePassword(current, next);
      setCurrent("");
      setNext("");
      setRepeat("");
      setChanged(true);
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  }

  const mark = (field: "current" | "new") =>
    error && (badFields === "all" || field === "new") ? { "aria-invalid": true, "aria-describedby": "account-password-error" } : {};

  return (
      <Panel title="Password">
        <form className="form" onSubmit={submit}>
          <label className="line">
            <span>Current password</span>
            <TextInput className="ctl" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} {...mark("current")} />
          </label>
          <label className="line">
            <span>New password</span>
            <TextInput className="ctl" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} {...mark("new")} />
          </label>
          <label className="line">
            <span>New password again</span>
            <TextInput className="ctl" type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} {...mark("new")} />
          </label>
          {error && (
            <p className="error" role="alert" id="account-password-error">
              {error}
            </p>
          )}
          {changed && <Status kind="finished">Password changed</Status>}
          <Button
            type="submit"
            variant="primary"
            disabled={busy || !current || !next || !repeat}
            why={!current || !next || !repeat ? "Fill in all three password fields first." : undefined}
          >
            Change password
          </Button>
        </form>
      </Panel>
  );
}
