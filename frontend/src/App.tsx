import { useEffect, useState, type FormEvent } from "react";
import { api, type Me } from "./api";
import Chat from "./Chat";
import Landing from "./Landing";
import Dashboard from "./Dashboard";
import Knowledge from "./Knowledge";
import Leave from "./Leave";
import Access from "./Access";
import Admin from "./Admin";
import People from "./People";
import Tickets from "./Tickets";
import { Approvals, Requests } from "./Work";

function SignIn({ done }: { done: () => void }) {
  const [error, setError] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    try {
      const r = await api<{ access_token: string }>("/auth/login", { email: f.get("email"), password: f.get("password") });
      sessionStorage.setItem("token", r.access_token);
      done();
    } catch (x) {
      setError((x as Error).message);
      setBusy(false);
    }
  }
  return (
    <main className="signin">
      <section className="pitch">
        <p className="eyebrow">CORPORA AI · Nexora Technologies</p>
        <h1>Welcome back to work, minus the chasing</h1>
        {["Answers that show their source", "Leave and tickets in one chat", "Nothing changes until you confirm"].map((t, i) => (
          <p key={t} className="point"><b>0{i + 1}</b>{t}</p>
        ))}
      </section>
      <form onSubmit={submit}>
        <h2>Sign in</h2>
        <p className="muted">Use your Nexora account.</p>
        <label>Email<input name="email" type="email" autoComplete="username" placeholder="you@nexora.example" required /></label>
        <label>Password<input name="password" type={show ? "text" : "password"} autoComplete="current-password" required /></label>
        <label className="check"><input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} />Show password</label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in →"}</button>
        <button type="button" className="outline" onClick={() => location.reload()}>Back to home</button>
      </form>
    </main>
  );
}

export default function App() {
  const [signedIn, setSignedIn] = useState(!!sessionStorage.getItem("token"));
  const [me, setMe] = useState<Me>();
  const [wantsSignIn, setWantsSignIn] = useState(false);
  const [perms, setPerms] = useState<Record<string, string>>({});
  const [page, setPage] = useState("Overview");
  const [draft, setDraft] = useState<{ text: string }>();
  const [error, setError] = useState("");

  useEffect(() => {
    if (!signedIn) return;
    Promise.all([api<Me>("/me"), api<{ permissions: Record<string, string> }>("/me/permissions")])
      .then(([m, p]) => { setMe(m); setPerms(p.permissions); })
      .catch((x: Error) => setError(x.message));
  }, [signedIn]);

  if (!signedIn) return wantsSignIn ? <SignIn done={() => setSignedIn(true)} /> : <Landing signIn={() => { setWantsSignIn(true); window.scrollTo(0, 0); }} />;
  if (!me) return <p className="pad">{error || "Loading your workspace…"}</p>;
  const approver = ["leave:approve", "access:approve", "access:fulfil"].some((p) => p in perms);
  const pages = ["Overview", "Assistant", "My requests", "Leave", "Access", "Tickets", "Knowledge", "People", ...("user:manage" in perms ? ["Admin"] : []), ...(approver ? ["Approvals"] : [])];

  return (
    <div className="shell app">
      <header>
        <strong>CORPORA AI</strong>
        <nav>
          {pages.map((p) => (
            <button key={p} aria-current={p === page ? "page" : undefined} onClick={() => setPage(p)}>{p}</button>
          ))}
        </nav>
        <span className="who">{me.full_name}</span>
        <button className="outline" onClick={() => { sessionStorage.removeItem("token"); location.reload(); }}>Sign out</button>
      </header>
      {page === "Overview" && <Dashboard me={me} ask={(text) => { setDraft({ text }); setPage("Assistant"); }} viewRequests={() => setPage("My requests")} />}
      <div hidden={page !== "Assistant"} className="home">
        <div className="desk"><Chat draft={draft} /></div>
      </div>
      {page === "My requests" && <Requests me={me} />}
      {page === "Leave" && <Leave me={me} approver={"leave:approve" in perms} />}
      {page === "Access" && <Access me={me} />}
      {page === "People" && <People />}
      {page === "Admin" && <Admin me={me} />}
      {page === "Tickets" && <Tickets me={me} agent={"ticket:update" in perms} />}
      {page === "Knowledge" && <Knowledge ask={(text) => { setDraft({ text }); setPage("Assistant"); }} />}
      {page === "Approvals" && <Approvals />}
    </div>
  );
}
