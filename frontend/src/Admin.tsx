import Heading from "./Heading";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Me } from "./api";
import type { Note } from "./News";
import type { Person } from "./People";

const ROLES = ["employee", "manager", "hr_staff", "it_support", "system_admin"];
type User = { id: string; email: string; full_name: string; department: string; manager_id: string | null; is_active: boolean; roles: string[] };
type Entry = { id: string; created_at: string; actor_id: string | null; action: string; target_type: string; outcome: string };

export default function Admin({ me }: { me: Me }) {
  const [tab, setTab] = useState("Users");
  const [users, setUsers] = useState<User[]>([]);
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [log, setLog] = useState<Entry[]>([]);
  const [outcome, setOutcome] = useState("");
  const [notes, setNotes] = useState<Note[]>([]);
  const [error, setError] = useState("");
  const [key, setKey] = useState(() => crypto.randomUUID());
  const fail = (x: Error) => setError(x.message);

  const load = useCallback(async () => {
    if (tab === "Users") {
      setUsers(await api<User[]>("/users?limit=200"));
      setTitles(Object.fromEntries((await api<Person[]>("/directory")).map((p) => [p.id, p.designation ?? ""])));
    } else if (tab === "Audit log") {
      setLog(await api<Entry[]>(`/audit-logs?limit=100${outcome && `&outcome=${outcome}`}`));
    } else setNotes(await api<Note[]>("/announcements"));
  }, [tab, outcome]);
  useEffect(() => { load().catch(fail); }, [load]);

  async function run(work: () => Promise<unknown>) {
    setError("");
    try { await work(); } catch (x) { fail(x as Error); }
    await load().catch(fail);
  }
  function submit(e: FormEvent<HTMLFormElement>, send: (values: Record<string, FormDataEntryValue>) => Promise<unknown>) {
    e.preventDefault();
    const form = e.currentTarget;
    void run(async () => {
      await send(Object.fromEntries(new FormData(form)));
      form.reset();
      setKey(crypto.randomUUID());
    });
  }
  const patch = (id: string, body: object) => void run(() => api(`/users/${id}`, body, "PATCH"));
  const older = () => void api<Entry[]>(`/audit-logs?limit=100&before=${encodeURIComponent(log[log.length - 1].created_at)}${outcome && `&outcome=${outcome}`}`).then((more) => setLog([...log, ...more])).catch(fail);
  const name = (id: string | null) => users.find((u) => u.id === id)?.full_name ?? (id === me.id ? me.full_name : id?.slice(0, 8) ?? "system");
  const managers = users.filter((u) => u.is_active && u.roles.includes("manager"));

  return (
    <main className="pad">
      <h1><Heading text="Administration" /></h1>
      <div className="filter">
        {["Users", "Audit log", "Announcements"].map((t) => <button key={t} className="outline" aria-pressed={t === tab} onClick={() => { setError(""); setTab(t); }}>{t}</button>)}
      </div>
      {error && <p className="error" role="alert">{error}</p>}

      {tab === "Users" && (
        <>
          <details className="panel">
            <summary>Create an account</summary>
            <form className="stack" onSubmit={(e) => submit(e, (v) => api("/users", { ...v, roles: ["employee"], manager_id: v.manager_id || null }))}>
              <label>Full name<input name="full_name" required /></label>
              <label>Email<input name="email" type="email" required /></label>
              <label>Department<input name="department" required /></label>
              <label>Temporary password (12+ characters)<input name="password" type="password" minLength={12} autoComplete="new-password" required /></label>
              <label>Manager<select name="manager_id"><option value="">None</option>{managers.map((m) => <option key={m.id} value={m.id}>{m.full_name}</option>)}</select></label>
              <button className="primary">Create account</button>
            </form>
          </details>
          {users.map((u) => (
            <details key={u.id} className="panel">
              <summary>{u.full_name} · {u.department} {!u.is_active && <span className="badge rejected">inactive</span>}</summary>
              <p className="muted">{u.email}</p>
              <form className="stack" onSubmit={(e) => { e.preventDefault(); const value = String(new FormData(e.currentTarget).get("designation")).trim(); if (value) patch(u.id, { designation: value }); }}>
                <label>Designation<input name="designation" maxLength={80} defaultValue={titles[u.id]} key={titles[u.id]} /></label>
                <button className="outline">Save designation</button>
              </form>
              <label className="stack">Manager
                <select value={u.manager_id ?? ""} onChange={(e) => patch(u.id, { manager_id: e.target.value || null })}>
                  <option value="">None</option>
                  {managers.filter((m) => m.id !== u.id).map((m) => <option key={m.id} value={m.id}>{m.full_name}</option>)}
                </select>
              </label>
              <fieldset disabled={u.id === me.id} className="filter">
                <legend>Roles</legend>
                {ROLES.map((r) => (
                  <label key={r} className="check"><input type="checkbox" checked={u.roles.includes(r)} onChange={(e) => confirm(`Change roles for ${u.full_name}?`) && patch(u.id, { roles: e.target.checked ? [...u.roles, r] : u.roles.filter((x) => x !== r) })} />{r.replace("_", " ")}</label>
                ))}
              </fieldset>
              {u.id !== me.id && <button className="outline" onClick={() => confirm(`${u.is_active ? "Deactivate" : "Reactivate"} ${u.full_name}?`) && patch(u.id, { is_active: !u.is_active })}>{u.is_active ? "Deactivate" : "Reactivate"}</button>}
            </details>
          ))}
        </>
      )}

      {tab === "Audit log" && (
        <>
          <label className="filter">Outcome<select value={outcome} onChange={(e) => setOutcome(e.target.value)}><option value="">All</option><option>success</option><option>denied</option><option>failure</option></select></label>
          <div className="scroll">
            <table>
              <thead><tr><th>When</th><th>Who</th><th>Action</th><th>Target</th><th>Outcome</th></tr></thead>
              <tbody>{log.map((x) => <tr key={x.id}><td>{new Date(x.created_at).toLocaleString()}</td><td>{name(x.actor_id)}</td><td>{x.action}</td><td>{x.target_type}</td><td>{x.outcome}</td></tr>)}</tbody>
            </table>
          </div>
          {log.length >= 100 && <button className="outline" onClick={older}>Load older</button>}
        </>
      )}

      {tab === "Announcements" && (
        <>
          <form className="stack panel" onChange={() => setKey(crypto.randomUUID())} onSubmit={(e) => submit(e, (v) => api("/announcements", v, "POST", { "Idempotency-Key": key }))}>
            <label>Title<input name="title" minLength={3} maxLength={120} required /></label>
            <label>Message<textarea name="body" minLength={3} maxLength={2000} rows={4} required /></label>
            <button className="primary">Publish</button>
          </form>
          {notes.map((n) => (
            <section key={n.id} className="panel">
              <strong>{n.title}</strong>
              <p className="prose">{n.body}</p>
              <button className="outline" onClick={() => confirm("Remove this announcement?") && void run(() => api(`/announcements/${n.id}`, undefined, "DELETE"))}>Remove</button>
            </section>
          ))}
        </>
      )}
    </main>
  );
}
