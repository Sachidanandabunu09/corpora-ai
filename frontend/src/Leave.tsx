import Heading from "./Heading";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Me } from "./api";

type Row = { id: string; user_id: string; leave_type: string; start_date: string; end_date: string; days: number; reason: string | null; status: string; requester: string; decider: string | null; decided_at: string | null };
type Balance = { leave_type: string; year: number; total_days: number; used_days: number; pending_days: number; available_days: number };
const iso = (y: number, m: number, d: number) => `${y}-${String(m + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;

export default function Leave({ me, approver }: { me: Me; approver: boolean }) {
  const [rows, setRows] = useState<Row[]>();
  const [balances, setBalances] = useState<Balance[]>([]);
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<string>();
  const [month, setMonth] = useState(() => new Date(new Date().getFullYear(), new Date().getMonth(), 1));
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [key, setKey] = useState(() => crypto.randomUUID());
  const load = useCallback(() => api<Row[]>("/leave/requests?limit=200").then(setRows).catch((x: Error) => setError(x.message)), []);
  const loadBalances = useCallback(() => api<Balance[]>("/leave/balances").then(setBalances).catch((x: Error) => setError(x.message)), []);
  useEffect(() => { void load(); void loadBalances(); }, [load, loadBalances]);

  async function act(path: string, body: object, question: string) {
    if (!confirm(question)) return;
    setError("");
    setNotice("");
    try {
      await api(path, body);
      setNotice("Leave request updated.");
    } catch (x) { setError((x as Error).message); }
    await Promise.all([load(), loadBalances()]);
  }

  async function apply(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setError("");
    setNotice("");
    try {
      const result = await api<{ duplicate?: boolean; warnings?: string[] }>("/leave/requests", Object.fromEntries(new FormData(form)), "POST", { "Idempotency-Key": key });
      form.reset();
      setKey(crypto.randomUUID());
      setNotice(result.duplicate ? "That leave request was already submitted." : `Leave request submitted${result.warnings?.length ? `: ${result.warnings.join(" ")}` : "."}`);
      await Promise.all([load(), loadBalances()]);
    } catch (x) { setError((x as Error).message); }
  }

  const y = month.getFullYear(), m = month.getMonth();
  const blanks = (month.getDay() + 6) % 7;
  const days = new Date(y, m + 1, 0).getDate();
  const shown = rows?.filter((r) => !status || r.status === status);
  const current = rows?.find((r) => r.id === open);
  const move = (n: number) => setMonth(new Date(y, m + n, 1));

  return (
    <main className="pad">
      <h1><Heading text="Leave" /></h1>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="muted" role="status">{notice}</p>}
      <section className="panel">
        <h2>Apply for leave</h2>
        {balances.length > 0 && (
          <div className="balances">
            {balances.map((b) => (
              <div key={`${b.leave_type}-${b.year}`} className="meter">
                <span>{b.leave_type} leave · {b.year}</span><b>{b.available_days}</b>
                <span className="muted">days available</span>
              </div>
            ))}
          </div>
        )}
        <form className="stack" onSubmit={apply} onChange={() => setKey(crypto.randomUUID())}>
          <label>Leave type
            <select name="leave_type" defaultValue="annual">
              <option value="annual">Annual</option><option value="sick">Sick</option><option value="casual">Casual</option>
            </select>
          </label>
          <label>Start date<input name="start_date" type="date" required /></label>
          <label>End date<input name="end_date" type="date" required /></label>
          <label>Reason (optional)<textarea name="reason" rows={2} maxLength={500} /></label>
          <button className="primary">Submit request</button>
        </form>
      </section>
      <div className="filter">
        <button className="outline" aria-label="Previous month" onClick={() => move(-1)}>←</button>
        <strong>{month.toLocaleDateString(undefined, { month: "long", year: "numeric" })}</strong>
        <button className="outline" aria-label="Next month" onClick={() => move(1)}>→</button>
      </div>
      <div className="calendar">
        {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => <b key={d}>{d}</b>)}
        {Array.from({ length: blanks }, (_, i) => <span key={`b${i}`} />)}
        {Array.from({ length: days }, (_, i) => {
          const day = iso(y, m, i + 1);
          const off = (blanks + i) % 7 > 4;
          const on = off ? [] : (rows ?? []).filter((r) => (r.status === "approved" || r.status === "pending") && r.start_date <= day && day <= r.end_date);
          return (
            <div key={day} className={`${off ? "off" : ""} ${day === new Date().toLocaleDateString("en-CA") ? "today" : ""}`}>
              {i + 1}
              {on.map((r) => <button key={r.id} className={`chipday ${r.status}`} onClick={() => setOpen(r.id)}>{r.user_id === me.id ? "You" : r.requester}</button>)}
            </div>
          );
        })}
      </div>
      <label className="filter">Status
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All</option><option>pending</option><option>approved</option><option>rejected</option><option>cancelled</option>
        </select>
      </label>
      <div className="split">
        <section className="panel">
          {!rows && !error && <p className="muted">Loading…</p>}
          {shown?.length === 0 && <p className="muted">No leave requests here.</p>}
          {shown?.map((r) => (
            <button key={r.id} className="entry" aria-pressed={r.id === open} onClick={() => setOpen(r.id)}>
              <span>{r.user_id === me.id ? "You" : r.requester} · {r.leave_type}<small>{r.start_date} to {r.end_date}</small></span>
              <span className={`badge ${r.status}`}>{r.status}</span>
            </button>
          ))}
        </section>
        {current && (
          <section className="panel">
            <h2>{current.requester}</h2>
            <p>{current.leave_type} leave · {current.days} working day{current.days === 1 ? "" : "s"}</p>
            <p>{current.start_date} to {current.end_date}</p>
            <p className="prose">{current.reason || "No reason given."}</p>
            <p><span className={`badge ${current.status}`}>{current.status}</span> {current.decider && `by ${current.decider}`} {current.decided_at && new Date(current.decided_at).toLocaleDateString()}</p>
            {current.status === "pending" && current.user_id === me.id && <button className="outline" onClick={() => void act(`/leave/requests/${current.id}/cancel`, {}, "Cancel this leave request?")}>Cancel leave</button>}
            {current.status === "pending" && current.user_id !== me.id && approver && (
              <div className="filter">
                <button className="primary" onClick={() => void act(`/leave/requests/${current.id}/decision`, { decision: "approve" }, "Approve this leave?")}>Approve</button>
                <button className="outline" onClick={() => void act(`/leave/requests/${current.id}/decision`, { decision: "reject" }, "Reject this leave?")}>Reject</button>
              </div>
            )}
          </section>
        )}
      </div>
    </main>
  );
}
