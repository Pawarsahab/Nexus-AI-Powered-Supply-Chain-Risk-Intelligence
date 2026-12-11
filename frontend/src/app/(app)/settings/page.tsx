"use client";

import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import useSWR from "swr";
import { plain } from "@/components/data";
import { ServerTable, Table } from "@/components/table";
import { ErrorNote, Facts, Labeled, Load, Note, PageHeader, Panel, Tabs, Tag, useToast } from "@/components/ui";
import { get, hardGo, request, send, type ApiError } from "@/lib/api";
import { stamp, words } from "@/lib/format";
import { refresh, useAction, useApi, useMe } from "@/lib/hooks";
import { can, ROLE_LABEL, ROLES } from "@/lib/roles";
import type { AlertSettings, AuditRow, Permission, Role, User } from "@/lib/types";

type Tab = "account" | "thresholds" | "access" | "users" | "audit";

export default function SettingsPage() {
  const sp = useSearchParams();
  const { user } = useMe();
  const admin = can(user?.role, "admin");
  const asked = sp.get("tab") as Tab | null;
  const [tab, setTab] = useState<Tab>(asked && ["account", "thresholds", "access", "users", "audit"].includes(asked) ? asked : "account");
  const items: { id: Tab; label: string }[] = [{ id: "account", label: "Your account" }, { id: "thresholds", label: "Alert thresholds" }, { id: "access", label: "Who can do what" }];
  if (admin) items.push({ id: "users", label: "Users" }, { id: "audit", label: "Audit log" });
  return (
    <>
      <PageHeader title="Settings">Your password, alert thresholds and access.</PageHeader>
      <div className="mb-4"><Tabs label="Settings" value={tab} onChange={setTab} items={items} /></div>
      {tab === "account" && user && <Account user={user} />}
      {tab === "thresholds" && <Thresholds admin={admin} />}
      {tab === "access" && <Access />}
      {tab === "users" && admin && user && <Users me={user} />}
      {tab === "audit" && admin && <Audit />}
    </>
  );
}

function Account({ user }: { user: User }) {
  const act = useAction();
  const [f, setF] = useState({ current: "", next: "", again: "" });
  const mismatch = !!f.again && f.next !== f.again;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (mismatch) return;
    const ok = await act.run(() => send("POST", "/auth/password", { current_password: f.current, new_password: f.next }));
    // Changing the password ends every session, this one too.
    if (ok) { await request("DELETE", "/api/session").catch(() => {}); hardGo("/login?ended=1"); }
  };
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Panel title="You"><Facts items={[["Name", user.full_name ?? "–"], ["Email", user.email], ["Role", ROLE_LABEL[user.role]], ["Last login", stamp(user.last_login_at)]]} /></Panel>
      <Panel title="Change your password" sub="You will be logged out everywhere and need to log in again.">
        <form className="max-w-sm space-y-3" onSubmit={(e) => void submit(e)}>
          {act.error && <ErrorNote error={act.error} />}
          <Labeled label="Current password"><input className="field" type="password" autoComplete="current-password" required value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} /></Labeled>
          <Labeled label="New password"><input className="field" type="password" autoComplete="new-password" required value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} /></Labeled>
          <Labeled label="New password again" hint={mismatch ? "The two do not match." : undefined}><input className="field" type="password" autoComplete="new-password" required aria-invalid={mismatch} value={f.again} onChange={(e) => setF({ ...f, again: e.target.value })} /></Labeled>
          <button className="btn btn-primary" disabled={act.busy || mismatch}>Change password</button>
        </form>
      </Panel>
    </div>
  );
}

function Thresholds({ admin }: { admin: boolean }) {
  const q = useApi<AlertSettings>("/alerts/settings");
  return (
    <div className="space-y-4">
      <Note>{admin ? "A change applies from the next alert run and is kept in the audit log. Reset goes back to the value in configs/alerts.yaml." : "Only an admin can change these."}</Note>
      <Load q={q} h={400}>
        {(d) => (
          <div className="grid items-start gap-4 lg:grid-cols-2">
            {Object.entries(d.thresholds).map(([rule, keys]) => (
              <Panel key={rule} title={words(rule)} sub={d.roles[rule] && `Handled by: ${d.roles[rule].map((r) => ROLE_LABEL[r]).join(", ")}`}>
                <div className="space-y-2">{Object.entries(keys).map(([k, v]) => <Threshold key={`${k}-${v}`} rule={rule} name={k} value={v} fallback={d.defaults[rule]?.[k]} admin={admin} />)}</div>
              </Panel>
            ))}
          </div>
        )}
      </Load>
    </div>
  );
}

function Threshold({ rule, name, value, fallback, admin }: { rule: string; name: string; value: number; fallback?: number; admin: boolean }) {
  const [v, setV] = useState(String(value));
  const act = useAction();
  const toast = useToast();
  const changed = fallback !== undefined && value !== fallback;
  const save = async (x: number | null) => {
    if (await act.run(() => send("PUT", `/alerts/settings/${rule}/${name}`, { value: x }))) { toast(x === null ? "Threshold reset" : "Threshold saved"); void refresh("/alerts/settings"); }
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); void save(Number(v)); }}>
      <div className="flex items-center gap-2 text-[13px]">
        <label className="flex flex-1 items-center justify-between gap-3">{words(name)}<input className="field w-28 text-right tabular-nums" type="number" step="any" required readOnly={!admin} value={v} onChange={(e) => setV(e.target.value)} /></label>
        {admin && <button className="btn" disabled={act.busy || v === "" || Number(v) === value} aria-label={`Save ${words(name)}`}>Save</button>}
        {admin && changed && <button type="button" className="btn btn-quiet" disabled={act.busy} onClick={() => void save(null)} aria-label={`Reset ${words(name)} to ${fallback}`}>Reset to {fallback}</button>}
        {!admin && changed && <Tag tone="accent">Default {fallback}</Tag>}
      </div>
      {act.error && <div className="mt-1"><ErrorNote error={act.error} /></div>}
    </form>
  );
}

function Access() {
  const q = useApi<Permission[]>("/meta/permissions");
  const [mine, setMine] = useState(false);
  return (
    <Panel title="Who can do what" sub="Read live from the API, which checks every call. This page only displays it." origin={q.meta?.data_origin} flush
      actions={<label className="flex items-center gap-1.5 text-[13px]"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> Changes only</label>}>
      <div className="pb-2"><Load q={q} h={400}>
        {(d) => <Table rows={d.filter((x) => !mine || x.method !== "GET")} rowKey={(r) => r.method + r.path} caption="Permissions" columns={[
          { key: "m", label: "Method", cell: (r) => <span className="font-mono text-xs">{r.method}</span> },
          { key: "p", label: "Endpoint", cell: (r) => <span className="font-mono text-xs">{r.path}</span> },
          { key: "r", label: "Roles", cell: (r) => (r.roles === "public" ? "Anyone" : r.roles.length === ROLES.length ? "Everyone logged in" : r.roles.map((x) => ROLE_LABEL[x]).join(", ")) },
          { key: "y", label: "You", cell: (r) => (r.allowed_for_you ? <Tag tone="good">Yes</Tag> : <Tag>No</Tag>) },
        ]} />}
      </Load></div>
    </Panel>
  );
}

function Users({ me }: { me: User }) {
  const q = useSWR<User[], ApiError>("/api/nexus/users", get);
  const act = useAction();
  const toast = useToast();
  const empty = { email: "", full_name: "", role: "analyst" as Role, password: "" };
  const [f, setF] = useState(empty);
  const create = async (e: FormEvent) => {
    e.preventDefault();
    const r = await act.run(() => send<User>("POST", "/users", { ...f, full_name: f.full_name.trim() || null }));
    if (r) { toast(`${r.email} added`); setF(empty); void q.mutate(); }
  };
  const change = async (u: User, body: Partial<Pick<User, "role" | "is_active">>) => {
    if (await act.run(() => send("PATCH", `/users/${u.user_id}`, body))) { toast(`${u.email} updated`); void q.mutate(); }
  };
  return (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
      <Panel title="Users" sub="Accounts are switched off, never deleted, so the audit log stays complete." flush>
        <div className="pb-2">
          {act.error && <div className="px-4 pb-2"><ErrorNote error={act.error} /></div>}
          <Load q={{ data: q.data, error: q.error, loading: q.isLoading, reload: q.mutate }} h={200}>
            {(d) => <Table rows={d} rowKey={(r) => r.user_id} caption="Users" columns={[
              { key: "e", label: "User", cell: (r) => <><span className="font-medium">{r.full_name ?? r.email}</span><span className="block text-xs text-ink-3">{r.email}</span></> },
              { key: "r", label: "Role", cell: (r) => <select className="field" aria-label={`Role of ${r.email}`} value={r.role} disabled={r.user_id === me.user_id || act.busy} onChange={(e) => void change(r, { role: e.target.value as Role })}>{ROLES.map((x) => <option key={x} value={x}>{ROLE_LABEL[x]}</option>)}</select> },
              { key: "a", label: "Status", cell: (r) => <Tag tone={r.is_active ? "good" : "plain"}>{r.is_active ? "Active" : "Off"}</Tag> },
              { key: "l", label: "Last login", cell: (r) => stamp(r.last_login_at) },
              { key: "x", label: "", cell: (r) => r.user_id !== me.user_id && <button type="button" className="btn" disabled={act.busy} onClick={() => void change(r, { is_active: !r.is_active })}>{r.is_active ? "Switch off" : "Switch on"}</button> },
            ]} />}
          </Load>
        </div>
      </Panel>
      <Panel title="Add a user">
        <form className="space-y-3" onSubmit={(e) => void create(e)}>
          <Labeled label="Email"><input className="field" type="email" required autoComplete="off" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Labeled>
          <Labeled label="Name"><input className="field" maxLength={120} autoComplete="off" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Labeled>
          <Labeled label="Role"><select className="field" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value as Role })}>{ROLES.map((x) => <option key={x} value={x}>{ROLE_LABEL[x]}</option>)}</select></Labeled>
          <Labeled label="First password" hint="They can change it here after logging in."><input className="field" type="password" required autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Labeled>
          <button className="btn btn-primary" disabled={act.busy}>Add user</button>
        </form>
      </Panel>
    </div>
  );
}

function Audit() {
  return (
    <ServerTable<AuditRow> title="Audit log" sub="Logins, decisions, threshold changes and account changes. It cannot be edited here." path="/audit" rowKey={(r) => r.audit_id} search="Action or detail"
      columns={[
        { key: "t", label: "When", sort: "created_at", cell: (r) => stamp(r.created_at), className: "whitespace-nowrap" },
        { key: "u", label: "Who", sort: "user_id", cell: (r) => r.user_email ?? "System" },
        { key: "a", label: "Action", sort: "action", cell: (r) => <span className="font-medium">{words(r.action)}</span> },
        { key: "e", label: "On", cell: (r) => (r.entity_type ? `${words(r.entity_type)} ${r.entity_id ?? ""}` : "–") },
        { key: "d", label: "Details", cell: (r) => <span className="text-xs text-ink-2">{r.details ? plain(r.details) : "–"}</span> },
      ]} />
  );
}
