import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { User } from "../api";
import { admin, member, mockFetch, models, settings, pickOption, valueOf, choicesOf } from "../test-utils";
import { SettingsPage } from "./SettingsPage";

afterEach(() => vi.unstubAllGlobals());

const firm = (lines: string[], version = 1) => ({
  company_id: null, version, lines, saved_by: "aina@firm.my", saved_at: "2026-11-22T09:00:00Z", source: "typed", comment_id: null, restored_from: null,
});

/** The Settings page on one of its sections. */
function show(user: User, section: string) {
  render(<SettingsPage user={user} />);
  fireEvent.click(screen.getByRole("tab", { name: section }));
}

function routes(extra = {}) {
  return {
    "GET /api/settings": { body: settings() },
    "GET /api/models": { body: { models } },
    "GET /api/guidance/firm": { body: { guidance: firm(["Leave non-controlling interest blank when the report prints no split."]), versions: [] } },
    ...extra,
  };
}

describe("Settings page", () => {
  it("lists the models and blocks the unavailable ones", async () => {
    mockFetch(routes());
    show(admin, "System");
    const reading = await screen.findByLabelText("Reading");
    expect(valueOf(reading)).toBe("gpt-6-luna");
    const options = choicesOf(reading).map((o) => [o.label, o.disabled]);
    expect(options).toEqual([
      ["GPT-6 Luna", false],
      ["GPT-6.1 Terra", false],
      ["Claude Opus 5.5", true],
    ]);
    expect(screen.getByLabelText("Extraction")).toBeInTheDocument();
    expect(screen.getByLabelText("Review")).toBeInTheDocument();
    expect(screen.getByText("Direct")).toBeInTheDocument();
  });

  it("offers exactly the house-style values the contract allows", async () => {
    mockFetch(routes());
    show(admin, "General");
    const values = async (label: string) =>
      choicesOf(await screen.findByLabelText(label)).map((o) => o.value);
    expect(await values("Body text")).toEqual(["justified", "left"]);
    expect(await values("Table font size")).toEqual(["9", "10", "11"]);
    expect(await values("Smallest table font")).toEqual(["8", "9"]);
    expect(await values("Double underline")).toEqual(["thick_bottom_border", "single_bottom_border"]);
  });

  it("shows the gateway set-up when it is live", async () => {
    mockFetch(routes({ "GET /api/settings": { body: { ...settings(), route: "gateway" } } }));
    show(admin, "System");
    expect(await screen.findByText("Gateway")).toBeInTheDocument();
  });

  it("saves only the field that changed", async () => {
    const puts: unknown[] = [];
    mockFetch(
      routes({
        "PUT /api/settings": (init: RequestInit | undefined) => {
          const change = JSON.parse(String(init?.body));
          puts.push(change);
          const current = settings();
          return {
            body: {
              ...current,
              ...change,
              models: { ...current.models, ...change.models },
              house_style: { ...current.house_style, ...change.house_style },
            },
          };
        },
      }),
    );
    show(admin, "System");
    pickOption(await screen.findByLabelText("Extraction"), "gpt-6.1-terra");
    await waitFor(() => expect(valueOf(screen.getByLabelText("Extraction"))).toBe("gpt-6.1-terra"));
    expect(puts[0]).toEqual({ models: { extraction: "gpt-6.1-terra" } });
    fireEvent.click(screen.getByRole("tab", { name: "General" }));

    fireEvent.click(screen.getByRole("switch", { name: "Code workbench" }));
    await waitFor(() => expect(screen.getByRole("switch", { name: "Code workbench" })).toHaveAttribute("aria-checked", "false"));
    expect(puts[1]).toEqual({ code_workbench: false });

    pickOption(screen.getByLabelText("Table font size"), "11");
    await waitFor(() => expect(valueOf(screen.getByLabelText("Table font size"))).toBe("11"));
    expect(puts[2]).toEqual({ house_style: { table_font_pt: 11 } });
  });

  it("says it is loading until both requests return", async () => {
    let answer: (value: Response) => void = () => {};
    const fetch = mockFetch(routes());
    const models = new Promise<Response>((resolve) => (answer = resolve));
    const real = fetch.getMockImplementation()!;
    fetch.mockImplementation((input, init) => (String(input) === "/api/models" ? models : real(input, init)));
    show(admin, "System");
    expect(screen.getByRole("status", { name: "Loading settings" })).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.getByRole("status", { name: "Loading settings" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Reading")).not.toBeInTheDocument();
    answer(new Response(JSON.stringify({ models: [] }), { status: 200, headers: { "Content-Type": "application/json" } }));
    expect(await screen.findByLabelText("Reading")).toBeInTheDocument();
    expect(screen.queryByText("Loading settings")).not.toBeInTheDocument();
  });

  it("shows only the error line when loading fails", async () => {
    mockFetch(routes({ "GET /api/models": { status: 500, body: { detail: "The model list could not be read." } } }));
    show(admin, "General");
    expect(await screen.findByRole("alert")).toHaveTextContent("The model list could not be read.");
    expect(screen.queryByText("Loading settings")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("notes a model outside the known families beside its role", async () => {
    const odd = { id: "gpt-7-nova", provider: "openai" as const, family: "other" as const, label: "GPT-7 Nova", available: true };
    const saved = { ...settings(), models: { reading: "gpt-6-luna", extraction: "gpt-7-nova", review: "gpt-6-luna" } };
    mockFetch(routes({ "GET /api/settings": { body: saved }, "GET /api/models": { body: { models: [...models, odd] } } }));
    show(admin, "System");
    await screen.findByLabelText("Reading");
    const notices = screen.getAllByText("Not a recognised model family. Default settings are used.");
    expect(notices).toHaveLength(1);
    expect(notices[0].closest(".line")).toHaveTextContent(/^Extraction/);
  });

  it("shows the server's sentence when a save fails", async () => {
    mockFetch(routes({ "PUT /api/settings": { status: 400, body: { detail: "That model cannot be used." } } }));
    show(admin, "General");
    fireEvent.click(await screen.findByRole("switch", { name: "Bold totals" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("That model cannot be used.");
    // Beside the control that failed, not above the panels.
    expect(alert.closest(".line")).toContainElement(screen.getByRole("switch", { name: "Bold totals" }));
    expect(screen.getByRole("switch", { name: "Bold totals" })).toHaveAttribute("aria-checked", "false");
  });

  it("clears a save error when the next save works, and shows a new one beside its own control", async () => {
    let fail = true;
    mockFetch(routes({ "PUT /api/settings": () => (fail ? { status: 422, body: { detail: "Pick a listed model." } } : { body: settings() }) }));
    show(admin, "General");
    pickOption(await screen.findByLabelText("Table font size"), "11");
    const alert = await screen.findByRole("alert");
    expect(alert.closest(".line")).toContainElement(screen.getByLabelText("Table font size"));
    fail = false;
    fireEvent.click(screen.getByRole("switch", { name: "Bold totals" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });

  it("tells someone who is not an admin why the controls are greyed out", async () => {
    mockFetch(routes());
    show(member, "General");
    expect(await screen.findByText("Only an admin can change these settings.")).toBeInTheDocument();
  });

  it("does not show the admin note to an admin", async () => {
    mockFetch(routes());
    show(admin, "General");
    await screen.findByLabelText("Body text");
    expect(screen.queryByText("Only an admin can change these settings.")).toBeNull();
  });

  it("is read-only for a user who is not an admin", async () => {
    const fetch = mockFetch(routes());
    show(member, "General");
    await screen.findByLabelText("Body text");
    for (const control of [...screen.getAllByRole("combobox"), ...screen.getAllByRole("switch")]) {
      expect(control).toBeDisabled();
    }
    fireEvent.click(screen.getByRole("switch", { name: "Code workbench" }));
    expect(fetch.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(false);
  });

  it("offers the sign-in limits and saves one at a time", async () => {
    const puts: unknown[] = [];
    mockFetch(
      routes({
        "PUT /api/settings": (init: RequestInit | undefined) => {
          const change = JSON.parse(String(init?.body));
          puts.push(change);
          return { body: { ...settings(), login: { ...settings().login, ...change.login } } };
        },
      }),
    );
    show(admin, "System");
    const idle = await screen.findByLabelText("Sign out after idle");
    expect(valueOf(idle)).toBe("60");
    expect(choicesOf(idle).map((o) => o.label)).toContain("1 hour");
    expect(valueOf(screen.getByLabelText("Attempts before lockout"))).toBe("5");
    expect(valueOf(screen.getByLabelText("Lockout time"))).toBe("15");
    pickOption(screen.getByLabelText("Lockout time"), "30");
    await waitFor(() => expect(valueOf(screen.getByLabelText("Lockout time"))).toBe("30"));
    expect(puts).toEqual([{ login: { lockout_minutes: 30 } }]);
  });

  it("keeps a saved sign-in limit that is not among the choices", async () => {
    mockFetch(routes({ "GET /api/settings": { body: { ...settings(), login: { idle_timeout_minutes: 45, max_attempts: 7, lockout_minutes: 15 } } } }));
    show(admin, "System");
    expect(valueOf(await screen.findByLabelText("Sign out after idle"))).toBe("45");
    expect(valueOf(screen.getByLabelText("Attempts before lockout"))).toBe("7");
  });

  it("downloads the server logs and the usage for an admin", async () => {
    const fetch = mockFetch(routes({ "GET /api/settings/records/logs": { body: {} }, "GET /api/settings/records/usage": { body: {} } }));
    const created = vi.fn(() => "blob:x");
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: created, revokeObjectURL: vi.fn() }));
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    show(admin, "General");
    fireEvent.click(await screen.findByRole("button", { name: "Download server logs" }));
    await waitFor(() => expect(created).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: "Download usage" }));
    await waitFor(() => expect(created).toHaveBeenCalledTimes(2));
    const urls = fetch.mock.calls.map(([url]) => String(url));
    expect(urls).toContain("/api/settings/records/logs");
    expect(urls).toContain("/api/settings/records/usage");
    expect(click).toHaveBeenCalledTimes(2);
    click.mockRestore();
  });

  it("shows the server's sentence when a download fails", async () => {
    mockFetch(routes({ "GET /api/settings/records/usage": { status: 403, body: { detail: "Only an admin can do this." } } }));
    show(admin, "General");
    fireEvent.click(await screen.findByRole("button", { name: "Download usage" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only an admin can do this.");
  });

  it("does not offer the records to someone who is not an admin", async () => {
    mockFetch(routes());
    show(member, "General");
    expect(await screen.findByRole("button", { name: "Download server logs" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Download usage" })).toBeDisabled();
  });

  it("lets an admin add a line of firm guidance as a new version", async () => {
    const puts: unknown[] = [];
    mockFetch(
      routes({
        "PUT /api/guidance/firm": (init: RequestInit | undefined) => {
          const body = JSON.parse(String(init?.body));
          puts.push(body);
          return { body: { guidance: firm(body.lines, 2), versions: [] } };
        },
      }),
    );
    show(admin, "General");
    fireEvent.change(await screen.findByLabelText("Firm conventions"), { target: { value: "Leave non-controlling interest blank when the report prints no split.\nGoods in transit are part of inventories." } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Firm conventions saved.")).toBeInTheDocument();
    expect(puts).toEqual([{ based_on: 1, lines: ["Leave non-controlling interest blank when the report prints no split.", "Goods in transit are part of inventories."] }]);
  });

  it("puts the default back for review and saves it only on Save changes", async () => {
    const puts: unknown[] = [];
    mockFetch(
      routes({
        "GET /api/guidance/firm": { body: { guidance: firm(["Old line."]), versions: [], defaults: ["Default line."] } },
        "PUT /api/guidance/firm": (init: RequestInit | undefined) => {
          const body = JSON.parse(String(init?.body));
          puts.push(body);
          return { body: { guidance: firm(body.lines, 2), versions: [] } };
        },
      }),
    );
    show(admin, "General");
    await screen.findByDisplayValue("Old line.");
    fireEvent.click(screen.getByRole("button", { name: "Restore default" }));
    expect(screen.getByLabelText("Firm conventions")).toHaveValue("Default line.");
    expect(puts).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Firm conventions saved.")).toBeInTheDocument();
    expect(puts).toEqual([{ based_on: 1, lines: ["Default line."] }]);
  });

  it("shows firm guidance read-only to someone who is not an admin", async () => {
    mockFetch(routes());
    show(member, "General");
    expect(await screen.findByText("Leave non-controlling interest blank when the report prints no split.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Firm conventions")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Remove/ })).toBeNull();
  });
});
