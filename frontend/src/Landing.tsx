import CurvedLoop from "./CurvedLoop";
import { useEffect, useState } from "react";
import LineWaves from "./LineWaves";

const STEPS = [
  ["Ask", "Write it your way", "Policy, leave, a broken VPN or access to a tool. Plain language is enough.", "#19d3c5"],
  ["Ground", "See the source", "Policy answers cite the document they came from, filtered to what your role may read.", "#f2b807"],
  ["Confirm", "You decide", "Anything that changes data is shown to you first and waits for your confirmation.", "#7ee2a0"],
  ["Record", "Leave a trail", "Actions are written to an append-only audit log, without your message text.", "#ee5d96"],
];
const TEAMS = [
  ["HR", "Leave balances, requests and approvals, plus policy questions."],
  ["IT", "Troubleshooting guidance, tickets and access requests."],
  ["Engineering", "The teams who build, and who need answers without waiting."],
  ["Management", "One inbox for the decisions waiting on you."],
  ["Administration", "Accounts, roles and the audit history."],
];
const GLYPHS = Array.from({ length: 900 }, (_, i) => ((i * 7919) % 17 === 0 ? "§" : (i * 31) % 13 === 0 ? "?" : "/")).join(" ");

export default function Landing({ signIn }: { signIn: () => void }) {
  const [step, setStep] = useState(0);
  useEffect(() => {
    if (!("IntersectionObserver" in window)) return;
    const reveal = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && e.target.classList.add("in")), { threshold: 0.15 });
    const active = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && setStep(Number((e.target as HTMLElement).dataset.step))), { rootMargin: "-45% 0px -45% 0px" });
    document.querySelectorAll(".reveal").forEach((el) => reveal.observe(el));
    document.querySelectorAll("[data-step]").forEach((el) => active.observe(el));
    return () => { reveal.disconnect(); active.disconnect(); };
  }, []);
  useEffect(() => {
    const root = document.querySelector<HTMLElement>(".landing")!;
    const moveDot = () => {
      const rail = root.querySelector<HTMLElement>(".rail")!;
      const box = rail.getBoundingClientRect();
      const p = Math.min(1, Math.max(0, (window.innerHeight / 2 - box.top) / (box.height || 1)));
      rail.style.setProperty("--p", `${p * 100}%`);
    };
    window.addEventListener("scroll", moveDot, { passive: true });
    moveDot();
    return () => { window.removeEventListener("scroll", moveDot); };
  }, []);
  const go = (id: string) => document.getElementById(id)?.scrollIntoView();

  return (
    <div className="landing">
      <div className="landing-waves" aria-hidden="true"><LineWaves speed={0.2} lineCount={56} lineWidth={1} glow={0.35} opacity={0.3} edgeFade={0.3} clickRipple={false} brightness={0.8} color1="#245b43" color2="#75dca0" color3="#245b43" /></div>
      <div className="progress" aria-hidden />
      <header>
        <strong>CORPORA AI</strong>
        <nav>
          {[["nexora", "Nexora"], ["how", "How it works"], ["security", "Security"]].map(([id, label]) => <button key={id} onClick={() => go(id)}>{label}</button>)}
        </nav>
        <button className="primary" onClick={signIn}>Sign in</button>
      </header>
      <section className="hero">
        <div>
        <h1>The workplace<br />you can <em>ask</em></h1>
        <p>CORPORA is the HR and IT assistant for Nexora Technologies. Ask a question, raise a ticket or apply for leave in one place.</p>
        <button className="primary" onClick={signIn}>Get started →</button>
        <button className="outline" onClick={() => go("how")}>See how it works</button>
        </div>
        <div className="card preview">
          <p className="eyebrow">Illustrative preview</p>
          <p className="bubble">Can I work from home on Friday?</p>
          <p>Here is what the remote work policy says.</p>
          <p className="source">[1] Remote Work Policy</p>
          <div className="proposal">
            <p className="eyebrow">Waiting for you</p>
            <p>Leave request · 2 working days</p>
            <span className="badge pending">Confirm or cancel</span>
          </div>
        </div>
      </section>
      <section className="block reveal">
        <p className="eyebrow">What you can do</p>
        <h2>Three jobs, one conversation</h2>
        <div className="teams">
          <article><h3>Find the answer</h3><p>Policy answers with the source document attached.</p></article>
          <article><h3>Manage leave</h3><p>Check balances, apply, and follow the manager’s decision.</p></article>
          <article><h3>Get IT help</h3><p>Troubleshooting guidance, tickets and access requests.</p></article>
        </div>
      </section>
      <div className="glyphs" aria-hidden>{GLYPHS}</div>

      <section id="nexora" className="block reveal">
        <p className="eyebrow">About Nexora</p>
        <h2>One company, five teams, one front door</h2>
        <p>Nexora Technologies is a simulated company created to demonstrate CORPORA. Its people, policies and records are synthetic.</p>
        <div className="teams">{TEAMS.map(([name, text]) => <article key={name}><h3>{name}</h3><p>{text}</p></article>)}</div>
      </section>

      <section id="how" className="steps">
        <div className="flow">
          <span className="rail" aria-hidden />
          {STEPS.map(([label, title, text, colour], i) => (
            <article key={label} data-step={i} className={i === step ? "on" : ""} style={{ ["--c" as string]: colour }}>
              <p className="eyebrow">0{i + 1} {label}</p><h2>{title}</h2><p>{text}</p>
            </article>
          ))}
        </div>
        <figure>
          <div className="card" style={{ borderColor: STEPS[step][3] }}>
            <p className="eyebrow">Illustrative preview</p>
            <p className="said">“I need two days off next week.”</p>
            {["Request understood", "Policy checked", "Waiting for your confirmation", "Recorded in the audit log"].map((t, i) => (
              <p key={t} className="row" style={{ opacity: i <= step ? 1 : 0.25 }}><i style={{ background: STEPS[i][3] }} />{t}</p>
            ))}
          </div>
        </figure>
      </section>

      <section id="security" className="block reveal">
        <p className="eyebrow">Security</p>
        <h2>Permission first, then the model</h2>
        <div className="teams">
          <article><h3>Your identity</h3><p>Comes from your sign-in, never from what you type.</p></article>
          <article><h3>Your permissions</h3><p>Checked by the server on every request.</p></article>
          <article><h3>Your approval</h3><p>Required before anything is changed.</p></article>
        </div>
      </section>
      <section className="block reveal">
        <h2>Ready when you are</h2>
        <button className="primary" onClick={signIn}>Sign in to CORPORA</button>
      </section>
      <div className="loop" aria-hidden="true">
        <CurvedLoop marqueeText="CORPORA AI ✦" speed={1.4} curveAmount={220} fontSize={84} />
      </div>
      <footer>CORPORA AI · Nexora Technologies (simulated) · 2026</footer>
    </div>
  );
}
