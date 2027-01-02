import Heading from "./Heading";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Me } from "./api";
import type { Note } from "./News";
import type { Person } from "./People";

const ROLES = ["employee", "manager", "hr_staff", "it_support", "system_admin"];
type User = { id: string; email: string; full_name: string; department: string; designation?: string | null; manager_id: string | null; is_active: boolean; roles: string[] };
type Department = { id: string; name: string; user_count: number; document_count: number };
type Entry = { id: string; created_at: string; actor_id: string | null; action: string; target_type: string; outcome: string };
type HealthCheck = { path: string; ok: boolean; data: Record<string, unknown> };

async function checkHealth(path: string): Promise<HealthCheck> {
  try {
    const response = await fetch(`/api/v1${path}`);
    const data = await response.json().catch(() => ({}));
    return { path, ok: response.ok, data: typeof data === "object" && data ? data : {} };
  } catch {
    return { path, ok: false, data: { status: "unreachable" } };
  }
}

export default function Admin({ me }: { me: Me }) {
  const [tab, setTab] = useState("Users");
  const [users, setUsers] = useState<User[]>([]);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [log, setLog] = useState<Entry[]>([]);
  const [outcome, setOutcome] = useState("");
  const [notes, setNotes] = useState<Note[]>([]);
  const [health, setHealth] = useState<HealthCheck[]>([]);
  const [error, setError] = useState("");
  const [key, setKey] = useState(() => crypto.randomUUID());
  const fail = (x: Error) => setError(x.message);

  const load = useCallback(async () => {
    if (tab === "Users") {
      const [people, directory, deps] = await Promise.all([
        api<User[]>("/users?limit=200"),
        api<Person[]>("/directory"),
        api<Department[]>("/admin/departments"),
      ]);
      setUsers(people);
      setTitles(Object.fromEntries(directory.map((p) => [p.id, p.designation ?? ""])));
      setDepartments(deps);
    } else if (tab === "Departments") {
      setDepartments(await api<Department[]>("/admin/departments"));
    } else if (tab === "Audit log") {
      setLog(await api<Entry[]>(`/audit-logs?limit=100${outcome && `&outcome=${outcome}`}`));
    } else if (tab === "Health") {
      setHealth(await Promise.all([checkHealth("/health"), checkHealth("/ready")]));
    } else {
      setNotes(await api<Note[]>("/announcements"));
    }
  }, [tab, outcome]);
  useEffect(() => { setError(""); load().catch(fail); }, [load]);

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
  function createAccount(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const roles = data.getAll("roles").map(String);
    const values = Object.fromEntries(data) as Record<string, string>;
    void run(async () => {
      await api("/users", {
        ...values,
        roles,
        manager_id: values.manager_id || null,
        department: values.department,
      });
      form.reset();
    });
  }
  const patch = (id: string, body: object) => void run(() => api(`/users/${id}`, body, "PATCH"));
  const older = () => {
    const last = log[log.length - 1];
    if (!last) return;
    void api<Entry[]>(`/audit-logs?limit=100&before=${encodeURIComponent(last.created_at)}&before_id=${last.id}${outcome && `&outcome=${outcome}`}`)
      .then((more) => setLog([...log, ...more.filter((entry) => !log.some((old) => old.id === entry.id))]))
      .catch(fail);
  };
  const name = (id: string | null) => users.find((u) => u.id === id)?.full_name ?? (id === me.id ? me.full_name : id?.slice(0, 8) ?? "system");
  const managers = users.filter((u) => u.is_active && u.roles.includes("manager"));

  return (
    <main className="pad">
      <h1><Heading text="Administration" /></h1>
      <div className="filter">
        {["Users", "Departments", "Audit log", "Announcements", "Health"].map((t) => <button key={t} className="outline" aria-pressed={t === tab} onClick={() => { setError(""); setTab(t); }}>{t}</button>)}
      </div>
      {error && <p className="error" role="alert">{error}</p>}

      {tab === "Users" && (
        <>
          <details className="panel">
            <summary>Create an account</summary>
            <form className="stack" onSubmit={createAccount}>
              <label>Full name<input name="full_name" required /></label>
              <label>Email<input name="email" type="email" required /></label>
              <label>Department
                <select name="department" required defaultValue={departments[0]?.name ?? ""}>
                  {departments.map((d) => <option key={d.id} value={d.name}>{d.name}</option>)}
                </select>
              </label>
              <label>Temporary password (12+ characters)<input name="password" type="password" minLength={12} autoComplete="new-password" required /></label>
              <label>Manager<select name="manager_id"><option value="">None</option>{managers.map((m) => <option key={m.id} value={m.id}>{m.full_name}</option>)}</select></label>
              <fieldset>
                <legend>Additional roles</legend>
                {ROLES.filter((r) => r !== "employee").map((r) => (
                  <label key={r} className="check"><input type="checkbox" name="roles" value={r} />{r.replace("_", " ")}</label>
                ))}
              </fieldset>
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
              <label className="stack">Department
                <select value={u.department} onChange={(e) => patch(u.id, { department: e.target.value })}>
                  {[...new Set([...departments.map((d) => d.name), u.department])].map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </label>
              <label className="stack">Manager
                <select value={u.manager_id ?? ""} onChange={(e) => patch(u.id, { manager_id: e.target.value || null })}>
                  <option value="">None</option>
                  {managers.filter((m) => m.id !== u.id).map((m) => <option key={m.id} value={m.id}>{m.full_name}</option>)}
                </select>
              </label>
              <fieldset disabled={u.id === me.id} className="filter">
                <legend>Roles</legend>
                {ROLES.map((r) => (
                  <label key={r} className="check"><input type="checkbox" checked={u.roles.includes(r)} onChange={(e) => confirm(`Change roles for ${u.full_name}?`) && patch(u.id, { roles: e.target.checked ? [...new Set([...u.roles, r])] : u.roles.filter((x) => x !== r) })} />{r.replace("_", " ")}</label>
                ))}
              </fieldset>
              {u.id !== me.id && <button className="outline" onClick={() => confirm(`${u.is_active ? "Deactivate" : "Reactivate"} ${u.full_name}?`) && patch(u.id, { is_active: !u.is_active })}>{u.is_active ? "Deactivate" : "Reactivate"}</button>}
            </details>
          ))}
        </>
      )}

      {tab === "Departments" && (
        <>
          <form className="stack panel" onSubmit={(e) => submit(e, (v) => api("/admin/departments", { name: v.name }))}>
            <label>New department name<input name="name" minLength={2} maxLength={59} pattern="[a-z][a-z0-9 -]{1,58}" placeholder="finance" required /></label>
            <button className="primary">Add department</button>
          </form>
          {departments.map((d) => (
            <section key={d.id} className="panel">
              <strong>{d.name}</strong> <span className="muted">{d.user_count} people · {d.document_count} documents</span>
              <form className="filter" onSubmit={(e) => submit(e, (v) => api(`/admin/departments/${d.id}`, { name: v.name }, "PATCH"))}>
                <input name="name" aria-label={`Rename ${d.name}`} defaultValue={d.name} minLength={2} maxLength={59} pattern="[a-z][a-z0-9 -]{1,58}" required />
                <button className="outline">Rename</button>
              </form>
              <button className="outline" onClick={() => confirm(`Delete the ${d.name} department?`) && void run(() => api(`/admin/departments/${d.id}`, undefined, "DELETE"))}>Delete</button>
            </section>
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

      {tab === "Health" && (
        <>
          <button className="outline" onClick={() => void load().catch(fail)}>Refresh checks</button>
          {health.map((check) => (
            <section key={check.path} className="panel">
              <h2>{check.path === "/health" ? "Service health" : "Readiness"}</h2>
              <p><span className={`badge ${check.ok ? "fulfilled" : "rejected"}`}>{check.ok ? "ok" : "not ready"}</span></p>
              <pre className="prose">{JSON.stringify(check.data, null, 2)}</pre>
            </section>
          ))}
        </>
      )}
    </main>
  );
}
