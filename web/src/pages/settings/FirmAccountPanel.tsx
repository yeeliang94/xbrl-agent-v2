import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError, errorMessage, type FirmAccount, type FirmAccountFields } from "../../api";
import { leaveFor, useCameBack } from "../../away";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Panel } from "../../components/Panel";
import { Skeleton } from "../../components/Skeleton";
import { Status } from "../../components/Status";
import { Switch } from "../../components/Switch";
import { TextInput } from "../../components/TextInput";
import { setFirmAccountOn } from "../../firmAccount";
import { stamp } from "./words";

type Field = keyof FirmAccountFields;
const FIELDS: { field: Field; label: string }[] = [
  { field: "app_address", label: "App address" },
  { field: "service_address", label: "Service address" },
  { field: "client_id", label: "Client ID" },
  { field: "email_domains", label: "Email domains" },
];

/** Where the firm's sign-in service is, and whether people log in with it. Settings are saved only by a log in
 * that worked with them, so a typing mistake never locks anyone out. */
export function FirmAccountPanel() {
  const [saved, setSaved] = useState<FirmAccount | null>(null);
  const [fields, setFields] = useState<FirmAccountFields | null>(null);
  const [loadError, setLoadError] = useState("");
  const [switchError, setSwitchError] = useState("");
  const [bad, setBad] = useState<Partial<Record<Field, string>>>({});
  const [testError, setTestError] = useState("");
  const [testing, setTesting] = useState(false);
  const [turningOff, setTurningOff] = useState(false);
  const [busy, setBusy] = useState(false);
  useCameBack(() => setTesting(false));

  useEffect(() => {
    let live = true;
    api
      .firmAccount()
      .then((now) => {
        if (!live) return;
        setSaved(now);
        setFirmAccountOn(now.on);
        // After a failed test, what was typed is shown again to be put right.
        setFields(now.failed?.fields ?? now.fields);
        setTestError(now.failed?.sentence ?? "");
      })
      .catch((problem) => live && setLoadError(errorMessage(problem)));
    return () => {
      live = false;
    };
  }, []);

  async function turn(on: boolean) {
    setSwitchError("");
    setBusy(true);
    try {
      const now = await api.switchFirmAccount(on);
      setSaved(now);
      setFirmAccountOn(now.on);
    } catch (problem) {
      setSwitchError(errorMessage(problem));
    } finally {
      setTurningOff(false);
      setBusy(false);
    }
  }

  async function test(event: FormEvent, typed: FirmAccountFields) {
    event.preventDefault();
    const empty = Object.fromEntries(FIELDS.filter(({ field }) => !typed[field].trim()).map(({ field }) => [field, "Fill this in."]));
    setBad(empty);
    setTestError("");
    if (Object.keys(empty).length) return;
    setTesting(true);
    try {
      leaveFor((await api.testFirmAccount(typed)).address);
    } catch (problem) {
      const field = problem instanceof ApiError ? (problem.field as Field | undefined) : undefined;
      if (field) setBad({ [field]: errorMessage(problem) });
      else setTestError(errorMessage(problem));
      setTesting(false);
    }
  }

  function showSaved() {
    setFields(saved?.fields ?? fields);
    setTestError("");
    setBad({});
  }

  if (!saved || !fields) {
    return (
      <Panel title="Firm account" className="form-loading">
        {loadError ? (
          <p className="error" role="alert">
            {loadError}
          </p>
        ) : (
          <Skeleton label="Loading the firm account settings" rows={8} />
        )}
      </Panel>
    );
  }

  const differs = FIELDS.some(({ field }) => fields[field] !== saved.fields[field]);

  return (
    <Panel title="Firm account">
      <div className="line">
        <span>Log in with firm account</span>
        {switchError && (
          <span className="error" role="alert">
            {switchError}
          </span>
        )}
        <Switch label="Log in with firm account" disabled={busy || testing} checked={saved.on} onChange={(on) => (on ? void turn(true) : setTurningOff(true))} />
      </div>
      <form className="form" onSubmit={(event) => void test(event, fields)} noValidate>
        {FIELDS.map(({ field, label }) => (
          <div className="line" key={field}>
            <label htmlFor={`firm-${field}`}>{label}</label>
            {bad[field] && (
              <span className="error" role="alert" id={`firm-${field}-error`}>
                {bad[field]}
              </span>
            )}
            <TextInput
              className="ctl"
              id={`firm-${field}`}
              autoComplete="off"
              spellCheck={false}
              disabled={testing}
              value={fields[field]}
              onChange={(e) => setFields({ ...fields, [field]: e.target.value })}
              aria-invalid={bad[field] ? true : undefined}
              aria-describedby={bad[field] ? `firm-${field}-error` : undefined}
            />
          </div>
        ))}
        <div className="line">
          <span>Client secret</span>
          <Status kind={saved.secret_found ? "neutral" : "attention"}>{saved.secret_found ? "Found in .env" : "Missing from .env"}</Status>
        </div>
        <div className="line">
          <span>Last test</span>
          {testError && !testing && (
            <span className="error" role="alert">
              {testError}
              {saved.on && saved.secret_found && differs && " The saved settings are still in use."}
            </span>
          )}
          <LastTest saved={saved} testing={testing} failed={testError !== ""} />
        </div>
        <div className="line">
          <span />
          <span className="firm-actions">
            <Button type="submit" variant="primary" disabled={testing}>
              Test and save
            </Button>
            {saved.passed_at && testError && differs && (
              <Button variant="quiet" disabled={testing} onClick={showSaved}>
                Show saved settings
              </Button>
            )}
          </span>
        </div>
      </form>
      {turningOff && <TurnOffDialog people={saved.people_without_password} busy={busy} onClose={() => setTurningOff(false)} onTurnOff={() => void turn(false)} />}
    </Panel>
  );
}

function LastTest({ saved, testing, failed }: { saved: FirmAccount; testing: boolean; failed: boolean }) {
  if (testing) return <Status kind="working">Opening the firm's sign-in page</Status>;
  if (failed) return <Status kind="failure">Failed</Status>;
  return <Status kind="neutral">{saved.passed_at ? `Passed, ${stamp(saved.passed_at)}` : "Not tested"}</Status>;
}

function TurnOffDialog({ people, busy, onClose, onTurnOff }: { people: number; busy: boolean; onClose: () => void; onTurnOff: () => void }) {
  const who = people === 1 ? "1 person has" : `${people} people have`;
  return (
    <Dialog
      open
      title="Turn off firm account log in?"
      onClose={onClose}
      actions={
        <>
          <Button variant="quiet" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="destructive" disabled={busy} onClick={onTurnOff}>
            Turn off
          </Button>
        </>
      }
    >
      <p className="meta">{people ? `${who} no password and will not be able to log in until an admin sets one.` : "People will log in with their passwords."}</p>
    </Dialog>
  );
}
