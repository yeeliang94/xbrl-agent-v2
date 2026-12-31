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

/** Never fails: without an answer the app offers the password, which an admin can always use. */
export async function loadFirmAccount(): Promise<void> {
  try {
    setFirmAccountOn((await api.logInMethods()).firm_account);
  } catch {
    // The value from before stays.
  }
}

function watch(tell: () => void): () => void {
  watching.add(tell);
  return () => watching.delete(tell);
}

export const useFirmAccountOn = (): boolean => useSyncExternalStore(watch, () => on);
