import { useEffect, useRef, useState } from "react";
import { api } from "./api";

type Citation = { number: number; title: string; source_path: string; excerpt: string };
type Context = { action_id?: string | null } & Record<string, unknown>;
type Reply = { conversation_id: string; status: string; reply: string; summary: string | null; citations?: Citation[]; context?: Context };
type Message = { mine: boolean; text: string; status?: string; citations?: Citation[] };

const LABELS: Record<string, string> = {
  answered: "Answered", no_answer: "No answer found", needs_input: "More detail needed",
  needs_confirmation: "Waiting for you", done: "Done", cancelled: "Cancelled", refused: "Not allowed", failed: "Failed",
};
const SUGGESTIONS = ["How many annual leave days do I have?", "My VPN keeps disconnecting", "What is the remote work policy?"];

export default function Chat({ draft }: { draft?: { text: string } }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [conversation, setConversation] = useState<string>();
  const [context, setContext] = useState<Context>();
  const [summary, setSummary] = useState<string | null>(null);
  const [source, setSource] = useState<Citation>();
  const [last, setLast] = useState("");

  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!draft) return;
    setText(draft.text);
    input.current?.focus();
  }, [draft]);

  async function call(path: string, body: unknown, shown: string) {
    setBusy(true);
    setError("");
    setMessages((m) => [...m, { mine: true, text: shown }]);
    try {
      const r = await api<Reply>(path, body);
      setConversation(r.conversation_id);
      setContext(r.context);
      setSummary(r.status === "needs_confirmation" ? r.summary : null);
      setMessages((m) => [...m, { mine: false, text: r.reply, status: r.status, citations: r.citations }]);
    } catch (x) {
      setError((x as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function send(message: string) {
    if (!message.trim() || busy) return;
    setText("");
    setLast(message);
    void call("/chat", { message, conversation_id: conversation, context }, message);
  }
  const decide = (verb: "confirm" | "cancel") =>
    void call(`/actions/${context!.action_id}/${verb}`, {}, verb === "confirm" ? "Confirm" : "Cancel");

  return (
    <main className={source ? "chat with-source" : "chat"}>
      <section>
        {messages.length === 0 && (
          <div>
            <p className="eyebrow">Assistant</p>
            <h1>What do you need today?</h1>
            {SUGGESTIONS.map((s) => <button key={s} className="outline" onClick={() => send(s)}>{s}</button>)}
          </div>
        )}
        <div aria-live="polite">
          {messages.map((m, i) => (
            <article key={i} className={m.mine ? "mine" : ""}>
              {m.status && <span className={`status ${m.status}`}>{LABELS[m.status] ?? m.status}</span>}
              <p>{m.text}</p>
              {m.citations?.map((c) => <button key={c.number} className="cite" onClick={() => setSource(c)}>[{c.number}] {c.title}</button>)}
            </article>
          ))}
          {busy && <p className="muted">Working on it…</p>}
        </div>
        {error && <p className="error" role="alert">{error} {last && <button className="outline" onClick={() => send(last)}>Retry</button>}</p>}
        {context?.action_id && (
          <div className="slip">
            <p className="eyebrow">Check before confirming</p>
            <p>{summary}</p>
            <button className="primary" disabled={busy} onClick={() => decide("confirm")}>Confirm</button>
            <button className="outline" disabled={busy} onClick={() => decide("cancel")}>Cancel</button>
          </div>
        )}
        <form onSubmit={(e) => { e.preventDefault(); send(text); }}>
          <input ref={input} aria-label="Message" placeholder="Ask CORPORA anything" maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
          <button className="primary" disabled={busy}>Send</button>
        </form>
      </section>
      {source && (
        <aside>
          <button className="outline" onClick={() => setSource(undefined)}>Close</button>
          <h2>{source.title}</h2>
          <p className="eyebrow">{source.source_path}</p>
          <p>{source.excerpt}</p>
        </aside>
      )}
    </main>
  );
}
