import Heading from "./Heading";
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
import { Home, Sparkles, ListChecks, CalendarDays, KeyRound, Ticket, BookOpen, Users, Shield, CheckCheck } from "lucide-react";
import { useSpotlight } from "./effects";
import MagnetLines from "./MagnetLines";
import Scanner from "./Scanner";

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
      <div className="signin-scanner-background" aria-hidden="true">
        <Scanner color1="#1d7654" color2="#75dca0" color3="#d9ffe8" speed={0.18} sweepSpeed={0.16} sweepWidth={1.45} trail={0.62} scale={1.55} frequency={1.8} ripple={0.16} bandDensity={9} lineWidth={1.05} glow={0.48} scanDirection="vertical" colorSpread={0.38} brightness={0.78} vignette={0.72} scanline scanlineIntensity={0.22} grain={false} opacity={0.48} mouseInteraction mouseRadius={0.55} mouseStrength={0.38} clickEffect="ping" />
      </div>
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
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useSpotlight();

  useEffect(() => {
    if (!signedIn) return;
    Promise.all([api<Me>("/me"), api<{ permissions: Record<string, string> }>("/me/permissions")])
      .then(([m, p]) => { setMe(m); setPerms(p.permissions); })
      .catch((x: Error) => setError(x.message));
  }, [signedIn]);

  if (!signedIn) return (
    <div className="app-root">
      <div className="app-content">{wantsSignIn ? <SignIn done={() => setSignedIn(true)} /> : <Landing signIn={() => { setWantsSignIn(true); window.scrollTo(0, 0); }} />}</div>
    </div>
  );
  if (!me) return (
    <div className="app-root">
      <div className="app-content pad">
        {error ? (
          <>
            <p className="error" role="alert">{error}</p>
            <button className="outline" onClick={() => { sessionStorage.removeItem("token"); location.reload(); }}>Sign in again</button>
          </>
        ) : <p className="muted">Loading your workspace…</p>}
      </div>
    </div>
  );
  const approver = ["leave:approve", "access:approve", "access:fulfil"].some((p) => p in perms);
  const pages = ["Overview", "Assistant", "My requests", "Leave", "Access", "Tickets", "Knowledge", "People", ...("user:manage" in perms ? ["Admin"] : []), ...(approver ? ["Approvals"] : [])];

  return (
    <div className="app-root">
      <div className="global-magnet-background" aria-hidden="true"><MagnetLines spacing={48} lineColor="#245b43" accentColor="#75dca0" lineWidth={1} lineHeight={12} radius={185} fade={0.82} edgeFade={0.18} stretch={0.22} reach={0} inertia={0.22} ripple={0.18} clickPulse={false} intro={true} idle={false} maxDevicePixelRatio={1.5} /></div>
      <div className="app-content">
    <div className="shell app">
      <header className="workspace-nav">
        <div className="workspace-brand"><span className="brand-mark">C</span><strong><Heading text="CORPORA AI" size={1.1} /></strong><small>NEXORA WORKSPACE</small></div>
        <button className="mobile-nav-toggle" aria-expanded={mobileNavOpen} aria-controls="workspace-navigation" onClick={() => setMobileNavOpen((v) => !v)}>{mobileNavOpen ? "Close" : "Menu"}</button>
        <nav id="workspace-navigation" className={mobileNavOpen ? "is-open" : ""} aria-label="Workspace navigation" style={{ ["--i" as string]: pages.indexOf(page) }}>
          {pages.map((p) => {
            const icons: Record<string, typeof Home> = { Overview: Home, Assistant: Sparkles, "My requests": ListChecks, Leave: CalendarDays, Access: KeyRound, Tickets: Ticket, Knowledge: BookOpen, People: Users, Admin: Shield, Approvals: CheckCheck };
            const Icon = icons[p];
            return <button key={p} aria-current={p === page ? "page" : undefined} onClick={() => { setPage(p); setMobileNavOpen(false); }}><span aria-hidden="true"><Icon size={17} /></span>{p}</button>;
          })}
        </nav>
        <div className="workspace-account"><span className="who">{me.full_name}<small>{me.roles.filter((r) => r !== "employee").map((r) => r.replaceAll("_", " ")).join(" · ") || me.department}</small></span><button className="signout-button" onClick={() => { sessionStorage.removeItem("token"); location.reload(); }}>Sign out</button></div>
      </header>
      {page === "Overview" && <Dashboard me={me} ask={(text) => { setDraft({ text }); setPage("Assistant"); }} viewRequests={() => setPage("My requests")} />}
      <div hidden={page !== "Assistant"} className="home">
        <div className="desk"><Chat draft={draft} /></div>
      </div>
      {page === "My requests" && <Requests me={me} />}
      {page === "Leave" && <Leave me={me} approver={"leave:approve" in perms} />}
      {page === "Access" && <Access me={me} canApprove={"access:approve" in perms} canFulfil={"access:fulfil" in perms} />}
      {page === "People" && <People />}
      {page === "Admin" && <Admin me={me} />}
      {page === "Tickets" && <Tickets me={me} agent={"ticket:update" in perms} />}
      {page === "Knowledge" && <Knowledge ask={(text) => { setDraft({ text }); setPage("Assistant"); }} perms={perms} />}
      {page === "Approvals" && <Approvals />}
    </div>
      </div>
    </div>
  );
}
