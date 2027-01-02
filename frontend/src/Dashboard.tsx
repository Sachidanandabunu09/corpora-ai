import Heading from "./Heading";
import { useEffect, useState } from "react";
import { api, type Me } from "./api";
import { CountUp } from "./effects";
import News from "./News";

type Row = Record<string, string | number | null>;
const words = (s: unknown) => String(s).replaceAll("_", " ");
const CLOSED_TICKET = ["resolved", "closed"];
const CLOSED_ACCESS = ["fulfilled", "rejected", "cancelled"];
const ACTIONS = [
  ["Apply for leave", "I want to apply for leave from "],
  ["Report an IT problem", "I need help with an IT problem: "],
  ["Request access", "I need access to "],
  ["Ask about a policy", "What is the policy on "],
];
const PATHS = ["/leave/balances", "/leave/requests?limit=200", "/tickets?limit=200", "/access-requests?limit=200"];

type Item = { key: string; label: string; status: string; date: string };
const item = (kind: string, label: string) => (r: Row, i: number): Item =>
  ({ key: `${kind}-${r.id ?? i}`, label, status: String(r.status), date: String(r.created_at ?? "") });
const leaveItem = (r: Row, i: number) => item("leave", `${words(r.leave_type)} leave from ${r.start_date}`)(r, i);
const ticketItem = (r: Row, i: number) => item("ticket", String(r.title))(r, i);
const accessItem = (r: Row, i: number) => item("access", `Access to ${r.resource}`)(r, i);

function List({ title, items, empty }: { title: string; items: Item[]; empty: string }) {
  return (
    <section className="panel">
      <h2>{title}</h2>
      {items.length === 0 && <p className="muted">{empty}</p>}
      {items.map((x) => <p key={x.key} className="item"><span>{x.label}</span><span className={`badge ${x.status}`}>{words(x.status)}</span></p>)}
    </section>
  );
}

export default function Dashboard({ me, ask, viewRequests }: { me: Me; ask: (prompt: string) => void; viewRequests: () => void }) {
  const [data, setData] = useState<Row[][]>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    setError("");
    Promise.all(PATHS.map((p) => api<Row[]>(p))).then(setData).catch((x: Error) => setError(x.message));
  }, [attempt]);

  function body() {
    if (error) return <p className="error" role="alert">{error} <button className="outline" onClick={() => setAttempt((n) => n + 1)}>Retry</button></p>;
    if (!data) return <p className="muted">Loading your overview…</p>;
    const [balances, ...lists] = data;
    const [leave, tickets, access] = lists.map((rows) => rows.filter((r) => r.user_id === me.id));
    const openTickets = tickets.filter((r) => !CLOSED_TICKET.includes(String(r.status))).map(ticketItem);
    const waiting = [
      ...leave.filter((r) => r.status === "pending").map(leaveItem),
      ...access.filter((r) => !CLOSED_ACCESS.includes(String(r.status))).map(accessItem),
    ];
    const recent = [...leave.map(leaveItem), ...tickets.map(ticketItem), ...access.map(accessItem)]
      .sort((a, b) => b.date.localeCompare(a.date)).slice(0, 6);
    return (
      <>
        <div className="balances">
          {balances.map((b) => (
            <div key={b.leave_type} className="meter">
              <span>{words(b.leave_type)} leave</span><b><CountUp to={Number(b.available_days)} /></b>
              <meter aria-label={`${words(b.leave_type)} leave available`} min={0} max={Number(b.total_days) || 1} value={Number(b.available_days)} />
              <span className="muted">days available</span>
            </div>
          ))}
        </div>
        <div className="panels">
          <List title={`Waiting for a decision (${waiting.length})`} items={waiting} empty="Nothing is waiting on anyone." />
          <List title={`Open IT tickets (${openTickets.length})`} items={openTickets} empty="No open tickets." />
          <List title="Recent activity" items={recent} empty="Nothing yet. Use a quick action to start." />
        </div>
        <button className="outline" onClick={viewRequests}>View all my requests</button>
      </>
    );
  }

  return (
    <main className="home dashboard">
      <div className="wrap">
        <div className="dashboard-heading"><div><p className="eyebrow">NEXORA WORKSPACE / OVERVIEW</p><h1><Heading text={`Good to see you, ${me.full_name.split(" ")[0]}.`} /></h1><p className="muted">Your work, requests and updates in one place.{me.manager ? ` You report to ${me.manager}.` : ""}</p></div><span className="today-label">Your workspace</span></div>
        <form className="dashboard-ask" onSubmit={(e) => { e.preventDefault(); const value = new FormData(e.currentTarget).get("ask"); if (typeof value === "string" && value.trim()) ask(value.trim()); }}><span aria-hidden="true">✳</span><input name="ask" aria-label="Ask CORPORA" placeholder="Ask about a policy, leave or IT issue…" /><button className="primary">Ask CORPORA</button></form>
        <div className="actions">
          {ACTIONS.map(([label, prompt]) => <button key={label} className="outline" onClick={() => ask(prompt)}>{label}</button>)}
        </div>
        <News />
        {body()}
      </div>
    </main>
  );
}
