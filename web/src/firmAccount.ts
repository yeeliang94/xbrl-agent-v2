// Whether people log in with the firm account. Asked once as the app opens, before anything is drawn, so no
// screen first shows a password and then takes it away.
import { useSyncExternalStore } from "react";
import { api } from "./api";

let on = false;
const watching = new Set<() => void>();

export function setFirmAccountOn(next: boolean): void {
  if (next === on) return;
  on = next;
  watching.forEach((tell) => tell());
}

/** The longest the app waits for the answer before it opens without it, in milliseconds. */
export const LONGEST_WAIT = 3000;

/** Never fails and never holds the app up: without an answer it offers the password, which an admin can always
 * use. An answer that comes later still counts. */
export function loadFirmAccount(): Promise<void> {
  const answered = api.logInMethods().then(
    (methods) => setFirmAccountOn(methods.firm_account),
    () => {}, // the value from before stays
  );
  return Promise.race([answered, new Promise<void>((resolve) => setTimeout(resolve, LONGEST_WAIT))]);
}

function watch(tell: () => void): () => void {
  watching.add(tell);
  return () => watching.delete(tell);
}

export const useFirmAccountOn = (): boolean => useSyncExternalStore(watch, () => on);
