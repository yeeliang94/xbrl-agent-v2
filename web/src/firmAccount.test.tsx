import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AdminUser, FirmAccount, User } from "./api";
import { App } from "./App";
import { LONGEST_WAIT, setFirmAccountOn } from "./firmAccount";
import { SettingsPage } from "./pages/SettingsPage";
import { admin, member, mockFetch, models, settings } from "./test-utils";

const assign = vi.hoisted(() => vi.fn());
vi.mock("./away", async (original) => {
  const away = await original<typeof import("./away")>();
  return { ...away, leaveFor: assign, leaveToLogIn: () => assign("/api/auth/sso/start") };
});

beforeEach(() => {
  assign.mockClear();
  sessionStorage.clear();
  window.location.hash = "";
});
afterEach(() => {
  vi.unstubAllGlobals();
  act(() => setFirmAccountOn(false));
});

const out = { "GET /api/auth/me": { status: 401, body: { detail: "Please sign in." } } };
const firmOn = { "GET /api/auth/methods": { body: { firm_account: true } } };
const sent = (fetch: ReturnType<typeof mockFetch>, path: string) =>
  fetch.mock.calls.filter(([url]) => url === path).map(([, init]) => (init?.body ? JSON.parse(String(init.body)) : undefined));

describe("Log in", () => {
  it("asks for the email and password when firm account log in is off", async () => {
    mockFetch(out);
    render(<App />);
    expect(await screen.findByLabelText("Email")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /firm account/ })).toBeNull();
  });

  it("goes to the firm's page, and lets an admin use a password instead", async () => {
    mockFetch({ ...out, ...firmOn });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Use an admin password" }));
    expect(screen.getByRole("heading", { name: "Admin log in" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use your firm account" }));
    fireEvent.click(screen.getByRole("button", { name: "Log in with your firm account" }));
    expect(assign).toHaveBeenCalledWith("/api/auth/sso/start");
    expect(screen.getByRole("button", { name: "Opening the firm's sign-in page" })).toBeDisabled();
  });

  it.each([
    ["no-account", "There is no account here for that email. Ask an admin to add it."],
    ["not-firm", "That is not a firm account. Choose your work account."],
    ["unfinished", "That log in was not finished. Start again."],
  ])("says why it was sent back: %s", async (code, sentence) => {
    window.location.hash = `#/login/${code}`;
    mockFetch({ ...out, ...firmOn });
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
  });

  it("shows nothing for a code it does not know, so an address cannot put words on the page", async () => {
    window.location.hash = "#/login/call-this-number";
    mockFetch({ ...out, ...firmOn });
    render(<App />);
    await screen.findByRole("button", { name: "Log in with your firm account" });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("asks an admin for their password once to connect the two", async () => {
    window.location.hash = "#/login/connect";
    let right = false;
    const fetch = mockFetch({
      ...out,
      ...firmOn,
      "POST /api/auth/sso/connect": () => (right ? { body: { user: admin } } : { status: 401, body: { detail: "The password is wrong." } }),
    });
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Connect firm account" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a-guess" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect firm account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The password is wrong.");
    right = true;
    fireEvent.click(screen.getByRole("button", { name: "Connect firm account" }));
    expect(await screen.findByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(sent(fetch, "/api/auth/sso/connect")).toHaveLength(2);
    expect(window.location.hash).toBe("#/");
  });

  it("does not say why the firm account failed again once an admin is in with a password", async () => {
    window.location.hash = "#/login/unavailable";
    mockFetch({ ...out, ...firmOn, "POST /api/auth/login/password": { body: { user: admin } } });
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot be used right now");
    fireEvent.click(screen.getByRole("button", { name: "Use an admin password" }));
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: admin.email } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "right-one" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.queryByText(/cannot be used right now/)).toBeNull();
  });

  it("starts again when connecting took too long, and does not blame the password", async () => {
    window.location.hash = "#/login/connect";
    mockFetch({ ...out, ...firmOn, "POST /api/auth/sso/connect": { status: 409, body: { detail: "That log in took too long. Start again." } } });
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Password"), { target: { value: "right-one" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect firm account" }));
    expect(await screen.findByRole("button", { name: "Log in with your firm account" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("That log in was not finished. Start again.");
  });

  it("never shows the password form while it waits to know that the firm account is used", async () => {
    let answer = () => {};
    const waiting = new Promise<void>((resolve) => (answer = resolve));
    const spy = mockFetch({ ...out, ...firmOn });
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url === "/api/auth/methods") await waiting;
      return spy(url, init);
    });
    render(<App />);
    await waitFor(() => expect(spy).toHaveBeenCalledWith("/api/auth/me", expect.anything()));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(screen.queryByLabelText("Password")).toBeNull();
    answer();
    expect(await screen.findByRole("button", { name: "Log in with your firm account" })).toBeInTheDocument();
  });

  it("opens without the answer when it never comes, and takes it if it does", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let answer = () => {};
    const waiting = new Promise<void>((resolve) => (answer = resolve));
    const spy = mockFetch({ ...out, ...firmOn });
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url === "/api/auth/methods") await waiting;
      return spy(url, init);
    });
    render(<App />);
    await act(() => vi.advanceTimersByTimeAsync(LONGEST_WAIT + 100));
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    answer();
    expect(await screen.findByRole("button", { name: "Log in with your firm account" })).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("tells someone who is logged in all the same that the log in did not finish", async () => {
    window.location.hash = "#/login/unfinished";
    mockFetch({ "GET /api/auth/me": { body: { user: admin } }, ...firmOn });
    render(<App />);
    expect(await screen.findByText("That log in was not finished. Start again.")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
  });

  it("returns to the screen the person was on before the trip to the firm's page", async () => {
    const away = await vi.importActual<typeof import("./away")>("./away");
    window.location.hash = "#/settings/account";
    vi.stubGlobal("location", { ...window.location, hash: "#/settings/account", assign: () => {} });
    away.leaveToLogIn();
    // The first try was sent back, and the login page has taken the result out of the address.
    for (const hash of ["#/login/unfinished", "#/"]) {
      vi.stubGlobal("location", { hash, assign: () => {} });
      away.leaveToLogIn();
    }
    vi.unstubAllGlobals();
    window.location.hash = "";
    mockFetch({ "GET /api/auth/me": { body: { user: member } }, ...firmOn, "GET /api/settings": { body: settings() }, "GET /api/models": { body: { models } } });
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Profile" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#/settings/account");
  });
});

const fields = { app_address: "https://xbrl.firm.my", service_address: "https://signin.firm.my/.well-known/openid-configuration", client_id: "xbrl", email_domains: "firm.my" };
const firm = (over: Partial<FirmAccount> = {}): FirmAccount => ({ on: false, fields, secret_found: true, passed_at: null, failed: null, people_without_password: 0, ...over });

function show(user: User, section: string, routes: Parameters<typeof mockFetch>[0] = {}) {
  const fetch = mockFetch({ "GET /api/settings": { body: settings() }, "GET /api/models": { body: { models } }, ...routes });
  render(<SettingsPage user={user} />);
  fireEvent.click(screen.getByRole("tab", { name: section }));
  return fetch;
}

describe("Firm account settings", () => {
  const panel = async () => within((await screen.findByLabelText("Client ID")).closest("section")!);

  it("names the empty fields and does not ask the server", async () => {
    const fetch = show(admin, "System", { "GET /api/admin/firm-account": { body: firm({ fields: { ...fields, client_id: "" } }) } });
    const page = await panel();
    fireEvent.click(page.getByRole("button", { name: "Test and save" }));
    expect(page.getByRole("alert")).toHaveTextContent("Fill this in.");
    expect(page.getByLabelText("Client ID")).toHaveAttribute("aria-invalid", "true");
    expect(sent(fetch, "/api/admin/firm-account/test")).toHaveLength(0);
  });

  it("sends what was typed and goes to the firm's page", async () => {
    const fetch = show(admin, "System", {
      "GET /api/admin/firm-account": { body: firm() },
      "POST /api/admin/firm-account/test": { body: { address: "https://signin.firm.my/authorize?x=1" } },
    });
    const page = await panel();
    fireEvent.change(page.getByLabelText("Client ID"), { target: { value: "xbrl-2" } });
    fireEvent.click(page.getByRole("button", { name: "Test and save" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://signin.firm.my/authorize?x=1"));
    expect(sent(fetch, "/api/admin/firm-account/test")).toEqual([{ ...fields, client_id: "xbrl-2" }]);
  });

  it("puts the server's refusal beside the field it names", async () => {
    show(admin, "System", {
      "GET /api/admin/firm-account": { body: firm() },
      "POST /api/admin/firm-account/test": { status: 422, body: { detail: "Enter the service's https address.", field: "service_address" } },
    });
    const page = await panel();
    fireEvent.click(page.getByRole("button", { name: "Test and save" }));
    expect(await page.findByRole("alert")).toHaveTextContent("Enter the service's https address.");
    expect(page.getByLabelText("Service address")).toHaveAttribute("aria-invalid", "true");
  });

  it("after a failed test shows what was typed, why, and that the saved settings still work", async () => {
    const failed = { at: "2026-12-31T09:00:00Z", sentence: "The firm's service did not accept the client ID and secret.", fields: { ...fields, client_id: "mistyped" } };
    show(admin, "System", { "GET /api/admin/firm-account": { body: firm({ on: true, passed_at: "2026-12-31T08:00:00Z", failed }) } });
    const page = await panel();
    expect(page.getByLabelText("Client ID")).toHaveValue("mistyped");
    expect(page.getByText("Failed")).toBeInTheDocument();
    expect(page.getByRole("alert")).toHaveTextContent("did not accept the client ID and secret. The saved settings are still in use.");
    fireEvent.click(page.getByRole("button", { name: "Show saved settings" }));
    expect(page.getByLabelText("Client ID")).toHaveValue("xbrl");
    expect(page.queryByRole("alert")).toBeNull();
  });

  it("does not speak of other settings when what was tested is what is saved", async () => {
    const failed = { at: "2026-12-31T09:00:00Z", sentence: "These settings are in use, but keeping them could not be confirmed.", fields };
    show(admin, "System", { "GET /api/admin/firm-account": { body: firm({ on: true, passed_at: "2026-12-31T09:00:00Z", failed }) } });
    const page = await panel();
    expect(page.getByRole("alert")).toHaveTextContent(/could not be confirmed\.$/);
    expect(page.queryByRole("button", { name: "Show saved settings" })).toBeNull();
  });

  it("shows why it cannot be turned on yet", async () => {
    show(admin, "System", {
      "GET /api/admin/firm-account": { body: firm() },
      "PUT /api/admin/firm-account": { status: 409, body: { detail: "Test and save the settings first." } },
    });
    const page = await panel();
    fireEvent.click(page.getByRole("switch", { name: "Log in with firm account" }));
    expect(await page.findByRole("alert")).toHaveTextContent("Test and save the settings first.");
    expect(page.getByRole("switch")).toHaveAttribute("aria-checked", "false");
  });

  it("asks before turning it off, and says who will be locked out", async () => {
    const fetch = show(admin, "System", {
      "GET /api/admin/firm-account": { body: firm({ on: true, people_without_password: 2 }) },
      "PUT /api/admin/firm-account": { body: firm() },
    });
    const page = await panel();
    fireEvent.click(page.getByRole("switch"));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("2 people have no password and will not be able to log in until an admin sets one.");
    expect(sent(fetch, "/api/admin/firm-account").filter(Boolean)).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(page.getByRole("switch")).toHaveAttribute("aria-checked", "false"));
    expect(sent(fetch, "/api/admin/firm-account").filter(Boolean)).toEqual([{ on: false }]);
  });
});

describe("People, with firm account log in on", () => {
  const person = (user: User, over: Partial<AdminUser> = {}): AdminUser => ({ ...user, disabled: false, created_at: "2026-10-01T08:00:00Z", password_set_at: null, last_sign_in_at: null, ...over });
  const second = person({ ...admin, email: "bo@firm.my", name: "Bo Tan" }, { has_password: false });
  const list = { "GET /api/admin/users": { body: { users: [person(admin), second, person(member)] } } };
  beforeEach(() => setFirmAccountOn(true));

  it("shows someone who is not an admin no password to change", () => {
    show(member, "Account");
    expect(screen.getByText("Firm account")).toBeInTheDocument();
    expect(screen.queryByLabelText("New password")).toBeNull();
  });

  it("lets an admin with a password change it", () => {
    show(admin, "Account");
    expect(screen.getByText("Firm account or password")).toBeInTheDocument();
    expect(screen.getByLabelText("New password")).toBeInTheDocument();
  });

  it("adds a person without showing a password", async () => {
    show(admin, "Users", { ...list, "POST /api/admin/users": { body: { user: person({ ...member, email: "new@firm.my", name: "New Person" }), temporary_password: null } } });
    fireEvent.click(await screen.findByRole("button", { name: "Add user" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "New Person" } });
    fireEvent.change(within(dialog).getByLabelText("Email"), { target: { value: "new@firm.my" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add user" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByText("New Person")).toBeInTheDocument();
  });

  it("offers a password for another admin, and none for anyone else", async () => {
    show(admin, "Users", { ...list, "POST /api/admin/users/bo%40firm.my/reset-password": { body: { user: second, temporary_password: "k7Qm-2xP9-vRaT" } } });
    fireEvent.click(await screen.findByText(member.name));
    expect(screen.queryByRole("button", { name: /password/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByText("Bo Tan"));
    fireEvent.click(screen.getByRole("button", { name: "Set password" }));
    expect(await screen.findByText("k7Qm-2xP9-vRaT")).toBeInTheDocument();
  });
});
