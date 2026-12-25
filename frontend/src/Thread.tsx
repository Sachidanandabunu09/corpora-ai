import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api } from "./api";

type Event = { id: string; kind: string; body: string; actor: string; created_at: string };
const LABEL: Record<string, string> = { comment: "commented", resolution: "resolved it", status: "changed status", priority: "changed priority", assignee: "assigned to" };

export default function Thread({ id, closed, agent, changed }: { id: string; closed: boolean; agent: boolean; changed: () => Promise<unknown> }) {
  const [events, setEvents] = useState<Event[]>([]);
  const [text, setText] = useState("");
  const [resolution, setResolution] = useState(false);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [error, setError] = useState("");
  const load = useCallback(() => api<Event[]>(`/tickets/${id}/events`).then(setEvents).catch((x: Error) => setError(x.message)), [id]);
  useEffect(() => { void load(); }, [load]);

  async function post(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await api(`/tickets/${id}/comments`, { body: text, resolution }, "POST", { "Idempotency-Key": key });
      setText("");
      setResolution(false);
      setKey(crypto.randomUUID());
      await Promise.all([load(), changed()]);
    } catch (x) {
      setError((x as Error).message);
    }
  }
  return (
    <div>
      <p className="eyebrow">History</p>
      {events.length === 0 && <p className="muted">No updates yet.</p>}
      <ol className="history">
        {events.map((x) => (
          <li key={x.id} className={x.kind}>
            <small>{x.actor} {LABEL[x.kind] ?? x.kind} · {new Date(x.created_at).toLocaleString()}</small>
            <span className="prose">{x.body}</span>
          </li>
        ))}
      </ol>
      {error && <p className="error" role="alert">{error}</p>}
      {!closed && (
        <form className="stack" onSubmit={post}>
          <label>Add a comment<textarea rows={3} maxLength={2000} required value={text} onChange={(e) => { setText(e.target.value); setKey(crypto.randomUUID()); }} /></label>
          {agent && <label className="check"><input type="checkbox" checked={resolution} onChange={(e) => { setResolution(e.target.checked); setKey(crypto.randomUUID()); }} />This is the resolution (marks the ticket resolved)</label>}
          <button className="primary">Post</button>
        </form>
      )}
    </div>
  );
}
