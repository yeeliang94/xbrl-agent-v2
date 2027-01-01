// The trip to the firm's sign-in page and back. It leaves the app, so what must survive it is kept in this tab.
import { useEffect } from "react";
import { hrefFor } from "./router";

const PLACE = "place-before-log-in";
const AT_LOGIN = /^#\/login(?:\/([a-z-]+))?$/;

/** Why a firm account log in was sent back, by the server's code (app/auth/sso). */
const REASONS = new Map([
  ["no-account", "There is no account here for that email. Ask an admin to add it."],
  ["disabled", "This account is disabled. Ask an admin."],
  ["other-account", "This account is connected to another firm account. Ask an admin to disable it and enable it again."],
  ["not-firm", "That is not a firm account. Choose your work account."],
  ["not-verified", "The firm's service has not verified that email. Ask IT."],
  ["no-email", "The firm's service did not give your email. Ask IT."],
  ["unfinished", "That log in was not finished. Start again."],
  ["unavailable", "The firm's sign-in service cannot be used right now. Try again in a few minutes."],
  ["off", "Firm account log in was turned off. Use your password."],
]);

/** How the last log in ended: the code in "#/login/no-account". */
export const logInResult = (): string => AT_LOGIN.exec(window.location.hash)?.[1] ?? "";

/** The sentence for a code. Nothing for one the app does not know, so an address cannot put words on the page. */
export const reasonFor = (code: string): string => REASONS.get(code) ?? "";

/** "", "#" and "#/" name no screen, and neither does a login address. */
const atNoScreen = (): boolean => window.location.hash.length < 3 || AT_LOGIN.test(window.location.hash);

export function leaveFor(address: string): void {
  window.location.assign(address);
}

/** Goes to the firm's sign-in page, noting the screen the person was on. On a second try the address is empty or a
 * login one, and the screen noted at the first still stands. */
export function leaveToLogIn(): void {
  if (!atNoScreen()) sessionStorage.setItem(PLACE, window.location.hash);
  leaveFor("/api/auth/sso/start");
}

/** Takes the result out of the address once the login page has it, so it is not said again after a log in. */
export function forgetLogInResult(): void {
  if (AT_LOGIN.test(window.location.hash)) window.history.replaceState(null, "", "#/");
}

/** After a log in: back to the screen the person was on, and never left on a login address. */
export function returnToPlace(): void {
  const place = sessionStorage.getItem(PLACE);
  sessionStorage.removeItem(PLACE);
  if (AT_LOGIN.test(window.location.hash) || (atNoScreen() && place)) window.location.replace(place || hrefFor({ name: "runs" }));
}

/** Runs when the browser's Back brings this page out of memory as it was left, mid-trip. */
export function useCameBack(reset: () => void): void {
  useEffect(() => {
    const shown = (event: PageTransitionEvent) => event.persisted && reset();
    window.addEventListener("pageshow", shown);
    return () => window.removeEventListener("pageshow", shown);
  });
}
