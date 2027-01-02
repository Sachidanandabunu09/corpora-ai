import Heading from "./Heading";
import { useEffect, useState, type FormEvent } from "react";
import { api } from "./api";

type Doc = { id: string; title: string; source_path: string; department: string; visibility: string; version: number; is_current: boolean; content?: string };

export default function Knowledge({ ask, perms = {} }: { ask: (prompt: string) => void; perms?: Record<string, string> }) {
  const [docs, setDocs] = useState<Doc[]>();
  const [q, setQ] = useState("");
  const [department, setDepartment] = useState("");
  const [open, setOpen] = useState<Doc>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reload, setReload] = useState(0);
  const canManage = "hr_doc:manage" in perms || "it_doc:manage" in perms;
  const fail = (x: Error) => setError(x.message);

  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => api<Doc[]>(`/documents?q=${encodeURIComponent(q)}`).then((d) => live && setDocs(d)).catch(fail), 250);
    return () => { live = false; clearTimeout(timer); };
  }, [q, reload]);

  async function upload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setError("");
    setNotice("");
    try {
      const result = await api<{ title: string; result: string }>("/documents", Object.fromEntries(new FormData(form)));
      form.reset();
      setNotice(`${result.title}: ${result.result}.`);
      setReload((n) => n + 1);
    } catch (x) { setError((x as Error).message); }
  }

  const shown = docs?.filter((d) => d.is_current && (!department || d.department.toLowerCase() === department));

  return (
    <main className="pad">
      <h1><Heading text="Knowledge" /></h1>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="muted" role="status">{notice}</p>}
      {canManage && (
        <details className="panel">
          <summary>Upload or update a document</summary>
          <form className="stack" onSubmit={upload}>
            <label>File name<input name="filename" pattern="[a-z0-9][a-z0-9._-]{0,90}\.md" placeholder="it-vpn-guide.md" required /></label>
            <label>Markdown with front matter (title, department, visibility)
              <textarea name="content" rows={8} minLength={10} maxLength={100000} placeholder={"---\ntitle: VPN guide\ndepartment: it\nvisibility: general\n---\n\nSteps…"} required />
            </label>
            <button className="primary">Upload document</button>
          </form>
        </details>
      )}
      <div className="filter">
        <input aria-label="Search documents" placeholder="Search policies and guides" maxLength={100} value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label="Department" value={department} onChange={(e) => setDepartment(e.target.value)}>
          <option value="">All departments</option><option value="hr">HR</option><option value="it">IT</option>
        </select>
      </div>
      <div className="split">
        <section className="panel">
          {!shown && !error && <p className="muted">Loading…</p>}
          {shown?.length === 0 && <p className="muted">No documents match.</p>}
          {shown?.map((d) => (
            <button key={d.id} className="entry" aria-pressed={d.id === open?.id} onClick={() => api<Doc>(`/documents/${d.id}`).then(setOpen).catch(fail)}>
              <span>{d.title}<small>{d.department.toUpperCase()} · version {d.version}</small></span>
            </button>
          ))}
        </section>
        {open && (
          <section className="panel">
            <h2>{open.title}</h2>
            <p className="eyebrow">{open.source_path} · {open.visibility}</p>
            <button className="outline" onClick={() => ask(`What does the ${open.title} say about `)}>Ask the assistant</button>
            <p className="prose">{open.content}</p>
          </section>
        )}
      </div>
    </main>
  );
}
