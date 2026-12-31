// The trip to the firm's sign-in page and back. It leaves the app, so what must survive it is kept in this tab.
import { useEffect } from "react";
import { hrefFor } from "./router";

const PLACE = "place-before-log-in";
const AT_LOGIN = /^#\/login(?:\/([a-z-]+))?$/;

/** Why the last log in was sent back: the code in "#/login/no-account". */
export const logInResult = (): string => AT_LOGIN.exec(window.location.hash)?.[1] ?? "";

export function leaveFor(address: string): void {
  window.location.assign(address);
}

/** Goes to the firm's sign-in page, noting the screen the person was on. */
export function leaveToLogIn(): void {
  if (!AT_LOGIN.test(window.location.hash)) sessionStorage.setItem(PLACE, window.location.hash);
  leaveFor("/api/auth/sso/start");
}

/** After a log in: back to the screen the person was on, and never left on a login address. */
export function returnToPlace(): void {
  const place = sessionStorage.getItem(PLACE);
  sessionStorage.removeItem(PLACE);
  const here = window.location.hash;
  if (AT_LOGIN.test(here) || (here.length < 3 && place)) window.location.replace(place || hrefFor({ name: "runs" }));
}

/** Runs when the browser's Back brings this page out of memory as it was left, mid-trip. */
export function useCameBack(reset: () => void): void {
  useEffect(() => {
    const shown = (event: PageTransitionEvent) => event.persisted && reset();
    window.addEventListener("pageshow", shown);
    return () => window.removeEventListener("pageshow", shown);
  });
}
