import { useEffect, useState, type FormEvent } from "react";
import { api, errorMessage, type User } from "../api";
import { leaveToLogIn, logInResult, useCameBack } from "../away";
import { Button } from "../components/Button";
import { Spinner } from "../components/Spinner";
import { TextInput } from "../components/TextInput";
import { loadFirmAccount, useFirmAccountOn } from "../firmAccount";
import { AuthLayout } from "./AuthLayout";

type Props = { onSignedIn: (user: User) => void };

/** Why a firm account log in was sent back, by the server's code (app/auth/sso). */
const REASONS: Record<string, string> = {
  "no-account": "There is no account here for that email. Ask an admin to add it.",
  disabled: "This account is disabled. Ask an admin.",
  "other-account": "This account is connected to another firm account. Ask an admin to disable it and enable it again.",
  "not-firm": "That is not a firm account. Choose your work account.",
  "not-verified": "The firm's service has not verified that email. Ask IT.",
  "no-email": "The firm's service did not give your email. Ask IT.",
  unfinished: "That log in was not finished. Start again.",
  unavailable: "The firm's sign-in service cannot be used right now. Try again in a few minutes.",
};

export function LoginPage({ onSignedIn }: Props) {
  const firmOn = useFirmAccountOn();
  const [result, setResult] = useState(logInResult);
  const [usePassword, setUsePassword] = useState(false);
  // An admin may have turned it on or off since this page was opened.
  useEffect(() => void loadFirmAccount(), []);

  if (result === "connect") return <ConnectForm onSignedIn={onSignedIn} onCancel={() => setResult("")} />;
  const reason = REASONS[result] ?? "";
  if (!firmOn) return <PasswordForm title="Log in" reason={reason} onSignedIn={onSignedIn} />;
  if (usePassword) return <PasswordForm title="Admin log in" onSignedIn={onSignedIn} onFirmAccount={() => setUsePassword(false)} />;
  return (
    <FirmAccountForm
      reason={reason}
      onPassword={() => {
        setResult("");
        setUsePassword(true);
      }}
    />
  );
}

function FirmAccountForm({ reason, onPassword }: { reason: string; onPassword: () => void }) {
  const [going, setGoing] = useState(false);
  useCameBack(() => setGoing(false));

  function submit(event: FormEvent) {
    event.preventDefault();
    setGoing(true);
    leaveToLogIn();
  }

  return (
    <AuthLayout title="Log in" onSubmit={submit}>
      {reason && !going && (
        <p className="error" role="alert">
          {reason}
        </p>
      )}
      <Button type="submit" variant="primary" disabled={going} icon={going ? <Spinner /> : undefined} autoFocus>
        {going ? "Opening the firm's sign-in page" : "Log in with your firm account"}
      </Button>
      <Button variant="quiet" disabled={going} onClick={onPassword}>
        Use an admin password
      </Button>
    </AuthLayout>
  );
}

function PasswordForm({ title, reason = "", onSignedIn, onFirmAccount }: Props & { title: string; reason?: string; onFirmAccount?: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onSignedIn(await api.login(email.trim(), password));
    } catch (failure) {
      setError(errorMessage(failure));
      setBusy(false);
    }
  }

  // A refused sign-in turns both fields red; the sentence below says why.
  const invalid = error ? true : undefined;
  const describedBy = error ? "login-error" : undefined;

  return (
    <AuthLayout title={title} onSubmit={submit}>
      <label className="field">
        <span>Email</span>
        <TextInput type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} aria-invalid={invalid} aria-describedby={describedBy} autoFocus />
      </label>
      <label className="field">
        <span>Password</span>
        <TextInput type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} aria-invalid={invalid} aria-describedby={describedBy} />
      </label>
      {(error || reason) && (
        <p className="error" role="alert" id="login-error">
          {error || reason}
        </p>
      )}
      <Button
        type="submit"
        variant="primary"
        disabled={busy || !email.trim() || !password}
        why={!email.trim() || !password ? "Enter your email and password first." : undefined}
      >
        Log in
      </Button>
      {onFirmAccount && (
        <Button variant="quiet" disabled={busy} onClick={onFirmAccount}>
          Use your firm account
        </Button>
      )}
    </AuthLayout>
  );
}

/** An admin's first firm account log in: their password here, once. An email address alone can pass to someone new. */
function ConnectForm({ onSignedIn, onCancel }: Props & { onCancel: () => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onSignedIn(await api.connectFirmAccount(password));
    } catch (failure) {
      setError(errorMessage(failure));
      setBusy(false);
    }
  }

  return (
    <AuthLayout title="Connect firm account" onSubmit={submit}>
      <p>Enter your password here once to connect your firm account to this admin account.</p>
      <label className="field">
        <span>Password</span>
        <TextInput type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} aria-invalid={error ? true : undefined} aria-describedby={error ? "connect-error" : undefined} autoFocus />
      </label>
      {error && (
        <p className="error" role="alert" id="connect-error">
          {error}
        </p>
      )}
      <Button type="submit" variant="primary" disabled={busy || !password} why={!password ? "Enter your password first." : undefined}>
        Connect firm account
      </Button>
      <Button variant="quiet" disabled={busy} onClick={onCancel}>
        Cancel
      </Button>
    </AuthLayout>
  );
}
