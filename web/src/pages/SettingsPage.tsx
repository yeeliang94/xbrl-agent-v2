import { useEffect, useState } from "react";
import { forgetSaved, useSaving } from "../saving";
import type { User } from "../api";
import { Tabs, tabId, type TabOption } from "../components/Tabs";
import { navigate, usePageTitle } from "../router";
import { AccountTab } from "./settings/AccountTab";
import { AuditTab } from "./settings/AuditTab";
import { GeneralTab } from "./settings/GeneralTab";
import { IssuesTab } from "./settings/IssuesTab";
import { SystemTab } from "./settings/SystemTab";
import { UsersTab } from "./settings/UsersTab";
import { useSettingsData } from "./settings/useSettingsData";
import "./settings/Settings.css";

type Tab = "account" | "general" | "system" | "users" | "audit" | "issues";

const FOR_EVERYONE: TabOption<Tab>[] = [
  { value: "account", label: "Account" },
  { value: "general", label: "General" },
];
// The server refuses these sections' routes to anyone else; leaving them out is only tidiness.
const FOR_ADMINS: TabOption<Tab>[] = [
  { value: "system", label: "System" },
  { value: "users", label: "Users" },
  { value: "audit", label: "Audit log" },
  { value: "issues", label: "Issues" },
];
const WIDE: Tab[] = ["users", "audit", "issues"];

/** Settings, one section at a time. The section is in the address ("#/settings/users"), so Back, a reload
 * and a shared link return to it. */
export function SettingsPage({ user, section }: { user: User; section?: string }) {
  const tabs = user.is_admin ? [...FOR_EVERYONE, ...FOR_ADMINS] : FOR_EVERYONE;
  const known = (value: string | undefined): Tab => tabs.find((t) => t.value === value)?.value ?? "account";
  const [tab, setTab] = useState<Tab>(() => known(section));
  // Back and Forward change the address; the section follows it.
  useEffect(() => setTab(known(section)), [section]);
  const data = useSettingsData();
  usePageTitle(tabs.find((t) => t.value === tab)?.label, "Settings");
  const saved = useSaving();
  useEffect(() => forgetSaved, []);
  const open = (next: Tab) => {
    setTab(next);
    navigate({ name: "settings", tab: next });
  };

  return (
    <>
      <div className="page-header">
        <h1>Settings</h1>
        <span className="spacer" />
        {saved && (
          <span className="meta mono" role="status">
            {saved}
          </span>
        )}
      </div>
      <div className="settings-tabs">
        <Tabs label="Section" panelId="settings-body" options={tabs} value={tab} onChange={open} />
      </div>
      <div id="settings-body" role="tabpanel" aria-labelledby={tabId("settings-body", tab)} className={WIDE.includes(tab) ? "settings-col" : "narrow"}>
        {tab === "account" && <AccountTab user={user} />}
        {tab === "general" && <GeneralTab data={data} locked={!user.is_admin} />}
        {user.is_admin && tab === "system" && <SystemTab data={data} />}
        {user.is_admin && tab === "users" && <UsersTab me={user} />}
        {user.is_admin && tab === "audit" && <AuditTab />}
        {user.is_admin && tab === "issues" && <IssuesTab />}
      </div>
    </>
  );
}
