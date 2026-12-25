import Heading from "./Heading";
import { CountUp } from "./effects";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, type Me } from "./api";

type Row = Record<string, string | number | null>;

function useLoad<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const refresh = useCallback(() => load().then(setData).catch((x: Error) => setError(x.message)), [load]);
  useEffect(() => { void refresh(); }, [refresh]);
  async function act(path: string, body: unknown = {}) {
    setError("");
    try { await api(path, body); } catch (x) { setError((x as Error).message); }
    await refresh();
  }
  return { data, error, act };
}

function Table({ title, rows, columns, actions }: { title: string; rows: Row[]; columns: string[]; actions?: (r: Row) => ReactNode }) {
  return (
    <section>
      <h2>{title}</h2>
      {rows.length === 0 ? <p className="muted">Nothing here yet.</p> : (
        <div className="scroll">
          <table>
            <thead><tr>{columns.map((c) => <th key={c}>{c.replaceAll("_", " ")}</th>)}{actions && <th />}</tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={r.id ?? i}>{columns.map((c) => <td key={c}>{c === "status" || c === "priority" ? <span className={`badge ${r[c]}`}>{String(r[c]).replaceAll("_", " ")}</span> : r[c]}</td>)}{actions && <td>{actions(r)}</td>}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const loadRequests = () => Promise.all(["/leave/balances", "/leave/requests?limit=200", "/tickets?limit=200", "/access-requests?limit=200"].map((p) => api<Row[]>(p)));

export function Requests({ me }: { me: Me }) {
  const { data, error, act } = useLoad(loadRequests);
  if (!data) return <p className="pad">{error || "Loading…"}</p>;
  const [balances, leave, tickets, access] = data;
  const mine = (rows: Row[]) => rows.filter((r) => r.user_id === me.id);
  return (
    <main className="pad">
      <h1><Heading text="My requests" /></h1>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="balances">
        {balances.map((b) => <div key={b.leave_type}><span className="eyebrow">{b.leave_type}</span><b><CountUp to={Number(b.available_days)} /></b>days available</div>)}
      </div>
      <Table title="Leave" rows={mine(leave)} columns={["leave_type", "start_date", "end_date", "days", "status"]}
        actions={(r) => r.status === "pending" &&
          <button className="outline" onClick={() => confirm("Cancel this leave request?") && act(`/leave/requests/${r.id}/cancel`)}>Cancel leave</button>} />
      <Table title="IT tickets" rows={mine(tickets)} columns={["title", "priority", "status"]} />
      <Table title="Access" rows={mine(access)} columns={["resource", "status"]} />
    </main>
  );
}

type Inbox = { leave_to_approve: Row[]; access_to_approve: Row[]; access_to_fulfil: Row[] };
const loadInbox = () => api<Inbox>("/approvals");

const loadHistory = () => Promise.all([api<Me>("/me"), api<Row[]>("/leave/requests?limit=200"), api<Row[]>("/access-requests?limit=200")]);

function History() {
  const { data } = useLoad(loadHistory);
  if (!data) return null;
  const [me, leave, access] = data;
  const decided = (rows: Row[]) => rows.filter((r) => r.user_id !== me.id && !String(r.status).startsWith("pending") && r.status !== "cancelled");
  return (
    <>
      <Table title="Decided leave" rows={decided(leave)} columns={["requester", "leave_type", "start_date", "days", "status", "decider"]} />
      <Table title="Access history" rows={decided(access)} columns={["requester", "resource", "status", "approver", "fulfiller"]} />
    </>
  );
}

export function Approvals() {
  const { data, error, act } = useLoad(loadInbox);
  const [past, setPast] = useState(false);
  if (!data) return <p className="pad">{error || "Loading…"}</p>;
  const buttons = (path: string, yes: string, label: string) => (
    <>
      <button className="primary" onClick={() => act(path, { decision: yes })}>{label}</button>
      <button className="outline" onClick={() => confirm("Reject this request?") && act(path, { decision: "reject" })}>Reject</button>
    </>
  );
  return (
    <main className="pad">
      <h1><Heading text="Approvals" /></h1>
      {error && <p className="error" role="alert">{error}</p>}
      <Table title="Leave" rows={data.leave_to_approve} columns={["requester", "leave_type", "start_date", "end_date", "days", "reason"]}
        actions={(r) => buttons(`/leave/requests/${r.id}/decision`, "approve", "Approve")} />
      <Table title="Access to approve" rows={data.access_to_approve} columns={["requester", "resource", "justification"]}
        actions={(r) => buttons(`/access-requests/${r.id}/decision`, "approve", "Approve")} />
      <Table title="Access to grant" rows={data.access_to_fulfil} columns={["requester", "resource", "justification"]}
        actions={(r) => buttons(`/access-requests/${r.id}/fulfil`, "fulfil", "Grant")} />
      <button className="outline" onClick={() => setPast(!past)}>{past ? "Hide history" : "Show history"}</button>
      {past && <History />}
    </main>
  );
}
