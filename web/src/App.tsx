import { useCallback, useEffect, useState } from "react";
import { api, errorMessage, setUnauthorizedHandler, type User } from "./api";
import { AppShell } from "./components/AppShell";
import { Button } from "./components/Button";
import { ToastProvider, useToast } from "./components/Toast";
import { AuthLayout } from "./pages/AuthLayout";
import { ChangePasswordPage } from "./pages/ChangePasswordPage";
import { LoginPage } from "./pages/LoginPage";
import { NewRunPage } from "./pages/NewRunPage";
import { RunsPage } from "./pages/RunsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { clearCommentDrafts, DraftUser } from "./pages/run/CommentBox";
import { RunPage } from "./pages/run/RunPage";
import { SetupPage } from "./pages/setup/SetupPage";
import { logInResult, reasonFor, returnToPlace } from "./away";
import { loadFirmAccount } from "./firmAccount";
import { hrefFor, useRoute } from "./router";

type Session =
  | { state: "loading" }
  | { state: "out" }
  | { state: "in"; user: User }
  | { state: "logout_failed"; user: User; error: string; busy: boolean };

export function App() {
  const [session, setSession] = useState<Session>({ state: "loading" });
  const [version, setVersion] = useState<string | null>(null);
  const route = useRoute();

  const [notice, setNotice] = useState("");
  const enter = useCallback((user: User) => {
    // An answer of the firm's page that came back too late, to someone who is logged in all the same.
    setNotice(reasonFor(logInResult()));
    returnToPlace();
    setSession({ state: "in", user });
  }, []);

  useEffect(() => {
    // A session that timed out keeps the person's unsent comments (kept per user) for when they sign back in.
    // While the app opens, the answer to `me` decides below: it waits to know which log in to show.
    setUnauthorizedHandler(() => setSession((cur) => (cur.state === "loading" ? cur : { state: "out" })));
    const methods = loadFirmAccount();
    api
      .me()
      .then(async (user) => {
        await methods;
        enter(user);
      })
      .catch(async () => {
        await methods;
        setSession({ state: "out" });
      });
    api
      .version()
      .then(setVersion)
      .catch(() => {}); // the shell then shows no version
    return () => setUnauthorizedHandler(() => {});
  }, [enter]);

  const logout = useCallback(async () => {
    setSession((cur) => (cur.state === "logout_failed" ? { ...cur, busy: true } : cur));
    try {
      await api.logout();
      clearCommentDrafts();
      setSession({ state: "out" });
    } catch (failure) {
      setSession((cur) =>
        cur.state === "in" || cur.state === "logout_failed"
          ? { state: "logout_failed", user: cur.user, error: errorMessage(failure), busy: false }
          : { state: "out" },
      );
    }
  }, []);

  if (session.state === "loading") return null;
  if (session.state === "out") return <LoginPage onSignedIn={enter} />;
  if (session.state === "logout_failed") {
    return (
      <AuthLayout
        title="Could not log out"
        onSubmit={(event) => {
          event.preventDefault();
          void logout();
        }}
      >
        <p className="error" role="alert">
          {session.error || "The server did not confirm log out, so your session may still be active."}
        </p>
        <Button type="submit" variant="primary" disabled={session.busy}>
          Try again
        </Button>
      </AuthLayout>
    );
  }

  const { user } = session;
  if (user.must_change_password) {
    return <ChangePasswordPage onChanged={(next) => setSession({ state: "in", user: next })} onLogout={logout} />;
  }

  return (
    <DraftUser.Provider value={user.email}>
      <ToastProvider>
        <Notice text={notice} />
        <AppShell
          user={user}
          onLogout={logout}
          runId={route.name === "run" || route.name === "setup" ? route.runId : null}
          version={version}
          nav={[
            { href: hrefFor({ name: "runs" }), label: "Runs", active: route.name !== "settings" && route.name !== "run" },
            { href: hrefFor({ name: "settings" }), label: "Settings", active: route.name === "settings" },
          ]}
        >
          {route.name === "settings" && <SettingsPage user={user} section={route.tab} />}
          {route.name === "runs" && <RunsPage user={user} />}
          {route.name === "new-run" && <NewRunPage />}
          {route.name === "setup" && <SetupPage key={route.runId} runId={route.runId} />}
          {route.name === "run" && <RunPage key={route.runId} runId={route.runId} view={route.view ?? null} user={user} />}
        </AppShell>
      </ToastProvider>
    </DraftUser.Provider>
  );
}

/** Says one thing as the app opens. */
function Notice({ text }: { text: string }) {
  const toast = useToast();
  useEffect(() => {
    if (text) toast({ text });
  }, [text, toast]);
  return null;
}
