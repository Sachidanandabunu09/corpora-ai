import Heading from "./Heading";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Me } from "./api";

type Row = { id: string; user_id: string; requester: string; resource: string; justification: string; status: string; approver: string | null; fulfiller: string | null; created_at: string; updated_at: string };
const TEXT: Record<string, string> = { pending_manager: "Waiting for manager", pending_it: "Waiting for IT", fulfilled: "Granted", rejected: "Rejected" };
const day = (s: string) => new Date(s).toLocaleDateString();

export default function Access({ me }: { me: Me }) {
  const [rows, setRows] = useState<Row[]>();
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [key, setKey] = useState(() => crypto.randomUUID());
  const load = useCallback(() => api<Row[]>("/access-requests?limit=200").then(setRows).catch((x: Error) => setError(x.message)), []);
  useEffect(() => { void load(); }, [load]);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setError("");
    try {
      await api("/access-requests", Object.fromEntries(new FormData(form)), "POST", { "Idempotency-Key": key });
      form.reset();
      setKey(crypto.randomUUID());
      await load();
    } catch (x) {
      setError((x as Error).message);
    }
  }
  const shown = rows?.filter((r) => !status || r.status === status);

  return (
    <main className="pad">
      <h1><Heading text="Access" /></h1>
      {error && <p className="error" role="alert">{error}</p>}
      <form className="stack panel" onSubmit={submit} onChange={() => setKey(crypto.randomUUID())}>
        <label>System or resource<input name="resource" minLength={2} maxLength={120} required /></label>
        <label>Why do you need it?<textarea name="justification" minLength={5} maxLength={1000} rows={3} required /></label>
        <button className="primary">Request access</button>
      </form>
      <label className="filter">Status
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All</option>
          {Object.entries(TEXT).map(([v, t]) => <option key={v} value={v}>{t}</option>)}
        </select>
      </label>
      {!rows && <p className="muted">Loading…</p>}
      {shown?.length === 0 && <p className="muted">No access requests here.</p>}
      {shown?.map((r) => (
        <details key={r.id} className="panel">
          <summary>{r.resource} · {r.user_id === me.id ? "You" : r.requester} <span className={`badge ${r.status}`}>{TEXT[r.status] ?? r.status}</span></summary>
          <p className="prose">{r.justification}</p>
          <p className="muted">Requested {day(r.created_at)}, last updated {day(r.updated_at)}</p>
          {r.approver && <p>Approved by {r.approver}</p>}
          {r.fulfiller && <p>Handled by IT: {r.fulfiller}</p>}
        </details>
      ))}
    </main>
  );
}
