import Heading from "./Heading";
import { useEffect, useState } from "react";
import { api } from "./api";

export type Person = { id: string; full_name: string; email: string; department: string; designation: string | null; manager: string | null };

export default function People() {
  const [people, setPeople] = useState<Person[]>();
  const [q, setQ] = useState("");
  const [department, setDepartment] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { api<Person[]>("/directory").then(setPeople).catch((x: Error) => setError(x.message)); }, []);
  const term = q.trim().toLowerCase();
  const shown = people?.filter((p) => (!department || p.department === department) && `${p.full_name} ${p.email} ${p.designation ?? ""}`.toLowerCase().includes(term));

  return (
    <main className="pad">
      <h1><Heading text="People" /></h1>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="filter">
        <input aria-label="Search people" placeholder="Search by name, email or title" value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label="Department" value={department} onChange={(e) => setDepartment(e.target.value)}>
          <option value="">All departments</option>
          {[...new Set(people?.map((p) => p.department))].sort().map((d) => <option key={d}>{d}</option>)}
        </select>
      </div>
      {!people && !error && <p className="muted">Loading…</p>}
      {shown?.length === 0 && <p className="muted">Nobody matches.</p>}
      <div className="split">
        {shown?.map((p) => (
          <section key={p.id} className="panel person">
            <span className="face" aria-hidden="true">{p.full_name.split(" ").map((w) => w[0]).join("").slice(0, 2)}</span>
            <strong>{p.full_name}</strong>
            <p className="muted">{p.designation ? `${p.designation} · ` : ""}{["hr", "it"].includes(p.department) ? p.department.toUpperCase() : p.department}</p>
            <p>{p.email}</p>
            {p.manager && <p className="muted">Reports to {p.manager}</p>}
          </section>
        ))}
      </div>
    </main>
  );
}
