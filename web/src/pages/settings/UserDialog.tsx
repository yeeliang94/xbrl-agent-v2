import { useState } from "react";
import { api, errorMessage, type AdminUser } from "../../api";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Status } from "../../components/Status";
import { useFirmAccountOn } from "../../firmAccount";
import { RoleChoice } from "./RoleOptions";
import { firstName, roleOf, stamp, type Role } from "./words";

export interface UserDialogProps {
  user: AdminUser;
  /** The signed-in admin's own email: their password is changed on Account, not reset here. */
  ownEmail: string;
  onClose: () => void;
  /** The account after a change that the list must show. */
  onChanged: (user: AdminUser) => void;
  /** A new temporary password to show once. */
  onReset: (user: AdminUser, temporaryPassword: string) => void;
}

/** One user: change role, reset password, disable or enable. */
export function UserDialog({ user, ownEmail, onClose, onChanged, onReset }: UserDialogProps) {
  const [role, setRole] = useState<Role>(roleOf(user));
  const [confirming, setConfirming] = useState<null | "reset" | "disable">(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const firmOn = useFirmAccountOn();
  // With firm account log in on, only an admin has any use for a password.
  const passwordHere = user.email !== ownEmail && (!firmOn || user.is_admin);

  /** Runs one change. The server's refusal (the last admin, say) is shown in the dialog. */
  async function act(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (problem) {
      setError(errorMessage(problem));
      setConfirming(null);
      setBusy(false);
    }
  }

  const saveRole = () => act(async () => onChanged(await api.setAdmin(user.email, role === "admin")));
  const toggle = () => act(async () => onChanged(await (user.disabled ? api.enableUser(user.email) : api.disableUser(user.email))));
  const reset = () =>
    act(async () => {
      const result = await api.resetPassword(user.email);
      onReset(result.user, result.temporary_password);
    });

  if (confirming === "reset") {
    return (
      <Dialog
        open
        title={`Reset ${firstName(user)}'s password?`}
        onClose={onClose}
        actions={
          <>
            <Button variant="quiet" onClick={() => setConfirming(null)}>Cancel</Button>
            <Button variant="destructive" disabled={busy} onClick={reset}>
              Reset password
            </Button>
          </>
        }
      >
        <p className="meta">The current password stops working straight away.</p>
      </Dialog>
    );
  }

  if (confirming === "disable") {
    return (
      <Dialog
        open
        title={`Disable ${firstName(user)}?`}
        onClose={onClose}
        actions={
          <>
            <Button variant="quiet" onClick={() => setConfirming(null)}>Cancel</Button>
            <Button variant="destructive" disabled={busy} onClick={toggle}>
              Disable user
            </Button>
          </>
        }
      >
        <p className="meta">{firstName(user)} will be signed out and unable to log in until enabled again.</p>
      </Dialog>
    );
  }

  return (
    <Dialog
      open
      title={user.name || user.email}
      onClose={onClose}
      actions={
        <>
          {passwordHere && (
            <Button disabled={busy} onClick={() => (user.has_password ? setConfirming("reset") : void reset())}>
              {user.has_password ? "Reset password" : "Set password"}
            </Button>
          )}
          <Button disabled={busy} onClick={() => (user.disabled ? void toggle() : setConfirming("disable"))}>
            {user.disabled ? "Enable" : "Disable"}
          </Button>
          <span className="spacer" />
          <Button variant="quiet" onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={busy || role === roleOf(user)}
            why={role === roleOf(user) ? "Change the role first." : undefined}
            onClick={saveRole}
          >
            Save role
          </Button>
        </>
      }
    >
      <div className="kv">
        <span>Email</span>
        <span>{user.email}</span>
        <span>Status</span>
        <Status kind={user.disabled ? "neutral" : "finished"}>{user.disabled ? "Disabled" : "Active"}</Status>
        <span>Last sign-in</span>
        <span>{user.last_sign_in_at ? stamp(user.last_sign_in_at) : "Never"}</span>
        {/* The role sits with the facts above it, its name on the left as theirs are. */}
        <span>Role</span>
        <RoleChoice value={role} onChange={setRole} />
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}
