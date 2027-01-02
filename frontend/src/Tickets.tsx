import Heading from "./Heading";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Me } from "./api";
import Thread from "./Thread";

type Ticket = { id: string; title: string; description: string; priority: string; status: string; requester: string; assignee: string | null; assignee_id: string | null; created_at: string; updated_at: string };
type Agent = { id: string; full_name: string };
// Mirrors the server's transition rules; the server still enforces them.
const NEXT: Record<string, string[]> = { open: ["in_progress", "resolved", "closed"], in_progress: ["open", "resolved", "closed"], resolved: ["open", "closed"], closed: [] };
const words = (s: string) => s.replaceAll("_", " ");
const day = (s: string) => new Date(s).toLocaleDateString();

export default function Tickets({ me, agent }: { me: Me; agent: boolean }) {
  const [rows, setRows] = useState<Ticket[]>();
  const [agents, setAgents] = useState<Agent[]>([]);
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<string>();
  const [error, setError] = useState("");
  const [key, setKey] = useState(() => crypto.randomUUID());
  const load = useCallback(
    () => api<Ticket[]>(`/tickets?limit=200${status && `&status=${status}`}`).then(setRows).catch((x: Error) => setError(x.message)),
    [status],
  );
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!agent) return;
    api<Agent[]>("/tickets/agents")
      .then((list) => setAgents(Array.isArray(list) ? list.filter((a) => a && a.full_name) : []))
      .catch(() => setAgents([]));
  }, [agent]);

  async function run(work: () => Promise<unknown>) {
    setError("");
    try { await work(); } catch (x) { setError((x as Error).message); }
    await load();
  }
  function raise(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    void run(async () => {
      const t = await api<Ticket>("/tickets", Object.fromEntries(new FormData(form)), "POST", { "Idempotency-Key": key });
      form.reset();
      setKey(crypto.randomUUID());
      setOpen(t.id);
    });
  }
  const current = rows?.find((t) => t.id === open);
  const change = (body: object) => void run(() => api(`/tickets/${current!.id}`, body, "PATCH"));

  return (
    <main className="pad">
      <h1><Heading text={agent ? "Support queue" : "IT tickets"} /></h1>
      {error && <p className="error" role="alert">{error}</p>}
      <details className="panel">
        <summary>Raise a ticket</summary>
        <form className="stack" onSubmit={raise} onChange={() => setKey(crypto.randomUUID())}>
          <label>Title<input name="title" minLength={3} maxLength={120} required /></label>
          <label>What is happening?<textarea name="description" minLength={5} maxLength={2000} rows={4} required /></label>
          <label>Priority<select name="priority" defaultValue="medium"><option>low</option><option>medium</option><option>high</option></select></label>
          <button className="primary">Submit ticket</button>
        </form>
      </details>
      <label className="filter">Status
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All</option>
          {Object.keys(NEXT).map((s) => <option key={s} value={s}>{words(s)}</option>)}
        </select>
      </label>
      <div className="split">
        <section className="panel">
          {!rows && !error && <p className="muted">Loading…</p>}
          {rows?.length === 0 && <p className="muted">No tickets here.</p>}
          {rows?.map((t) => (
            <button key={t.id} className="entry" aria-pressed={t.id === open} onClick={() => setOpen(t.id)}>
              <span>{t.title}<small>{agent ? `${t.requester} · ` : ""}{day(t.created_at)} · {t.priority}</small></span>
              <span className={`badge ${t.status}`}>{words(t.status)}</span>
            </button>
          ))}
        </section>
        {current && (
          <section className="panel">
            <h2>{current.title}</h2>
            <p className="eyebrow">{current.requester} · updated {day(current.updated_at)}</p>
            <p className="prose">{current.description}</p>
            <p>Assigned to: {current.assignee ?? "nobody yet"}</p>
            <p><span className={`badge ${current.status}`}>{words(current.status)}</span> <span className={`badge ${current.priority}`}>{current.priority}</span></p>
            {agent && current.status !== "closed" && (
              <div className="stack">
                <label>Move to
                  <select value="" onChange={(e) => change({ status: e.target.value })}>
                    <option value="" disabled>Choose a status</option>
                    {NEXT[current.status].map((s) => <option key={s} value={s}>{words(s)}</option>)}
                  </select>
                </label>
                <label>Priority<select value={current.priority} onChange={(e) => change({ priority: e.target.value })}><option>low</option><option>medium</option><option>high</option></select></label>
                <label>Assignee
                  <select value={current.assignee_id ?? ""} onChange={(e) => change({ assignee_id: e.target.value || null })}>
                    <option value="">Unassigned</option>
                    {agents.map((a) => <option key={a.id} value={a.id}>{a.full_name}</option>)}
                  </select>
                </label>
                <button className="outline" onClick={() => change({ assignee_id: current.assignee_id === me.id ? null : me.id })}>
                  {current.assignee_id === me.id ? "Unassign me" : "Assign to me"}
                </button>
              </div>
            )}
            <Thread key={current.id + current.updated_at} id={current.id} closed={current.status === "closed"} agent={agent} changed={load} />
          </section>
        )}
      </div>
    </main>
  );
}
