import { useState, type FormEvent } from "react";
import { api, errorMessage, type User } from "../api";
import { Button } from "../components/Button";
import { TextInput } from "../components/TextInput";
import { AuthLayout } from "./AuthLayout";

export function LoginPage({ onSignedIn }: { onSignedIn: (user: User) => void }) {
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
    <AuthLayout title="Log in" onSubmit={submit}>
      <label className="field">
        <span>Email</span>
        <TextInput type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} aria-invalid={invalid} aria-describedby={describedBy} autoFocus />
      </label>
      <label className="field">
        <span>Password</span>
        <TextInput type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} aria-invalid={invalid} aria-describedby={describedBy} />
      </label>
      {error && (
        <p className="error" role="alert" id="login-error">
          {error}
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
    </AuthLayout>
  );
}
