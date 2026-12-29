import Heading from "./Heading";
import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { api } from "./api";

type Citation = { number: number; title: string; source_path: string; excerpt: string; score?: number };
type Context = { task?: string | null; draft?: Record<string, unknown> | null; action_id?: string | null } & Record<string, unknown>;
type Reply = { conversation_id: string; status: string; reply: string; summary: string | null; citations?: Citation[]; context?: Context };
type Message = { id?: string; mine: boolean; text: string; status?: string; citations?: Citation[] };
type Conversation = { id: string; title: string; updated_at: string; message_count: number };
type StoredMessage = { id: string; role: "user" | "assistant"; content: string; metadata_json?: { status?: string; citations?: Citation[]; summary?: string | null; context?: Context } | null };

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
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [context, setContext] = useState<Context>();
  const [summary, setSummary] = useState<string | null>(null);
  const [source, setSource] = useState<Citation>();
  const [last, setLast] = useState("");
  const [historyBusy, setHistoryBusy] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Conversation>();
  const [historyWidth, setHistoryWidth] = useState(280);
  const input = useRef<HTMLInputElement>(null);

  const refreshConversations = useCallback(async () => {
    try { setConversations(await api<Conversation[]>("/conversations")); }
    catch (x) { setError((x as Error).message); }
  }, []);
  useEffect(() => { void refreshConversations(); }, [refreshConversations]);
  useEffect(() => {
    if (!draft) return;
    setText(draft.text);
    input.current?.focus();
  }, [draft]);

  async function openConversation(id: string) {
    if (busy || historyBusy) return;
    setHistoryBusy(true); setError("");
    try {
      const rows = await api<StoredMessage[]>(`/conversations/${id}/messages`);
      setConversation(id);
      setMessages(rows.map((m) => ({
        id: m.id, mine: m.role === "user", text: m.content,
        status: m.metadata_json?.status,
        citations: m.metadata_json?.citations,
      })));
      const lastAssistant = [...rows].reverse().find((m) => m.role === "assistant");
      setContext(lastAssistant?.metadata_json?.context);
      setSummary(lastAssistant?.metadata_json?.summary ?? null);
      setSource(undefined);
    } catch (x) { setError((x as Error).message); }
    finally { setHistoryBusy(false); }
  }
  function newConversation() {
    if (busy) return;
    setConversation(undefined); setMessages([]); setContext(undefined); setSummary(null); setSource(undefined); setError("");
    input.current?.focus();
  }
  function removeConversation(id: string) {
    if (busy) return;
    setDeleteTarget(conversations.find((item) => item.id === id));
  }

  async function confirmRemoveConversation(id: string) {
    try {
      await api<void>(`/conversations/${id}`, undefined, "DELETE");
      setDeleteTarget(undefined);
      if (conversation === id) newConversation();
      await refreshConversations();
    } catch (x) { setError((x as Error).message); }
  }

  async function call(path: string, body: unknown, shown: string) {
    setBusy(true); setError("");
    setMessages((m) => [...m, { mine: true, text: shown }]);
    try {
      const r = await api<Reply>(path, body);
      setConversation(r.conversation_id); setContext(r.context);
      setSummary(r.status === "needs_confirmation" ? r.summary : null);
      setMessages((m) => [...m, { mine: false, text: r.reply, status: r.status, citations: r.citations }]);
      await refreshConversations();
    } catch (x) { setError((x as Error).message); }
    finally { setBusy(false); }
  }
  function send(message: string) {
    if (!message.trim() || busy) return;
    setText(""); setLast(message);
    void call("/chat", { message, conversation_id: conversation, context }, message);
  }
  const decide = (verb: "confirm" | "cancel") =>
    void call(`/actions/${context!.action_id}/${verb}`, {}, verb === "confirm" ? "Confirm" : "Cancel");

  return (
    <main
      className={source ? "chat with-source" : "chat chat-history-layout"}
      style={{ "--history-width": `${historyWidth}px` } as CSSProperties}
    >
      <aside className="conversation-sidebar" aria-label="Conversation history">
        <div className="history-heading"><span className="eyebrow">Your conversations</span><button className="primary" onClick={newConversation}>＋ New</button></div>
        {historyBusy && <p className="muted">Loading history…</p>}
        {conversations.length === 0 && <p className="muted">Your saved conversations will appear here.</p>}
        <div className="conversation-list">
          {(["Today", "Yesterday", "Previous 7 days", "Earlier"] as const).map((group) => {
            const now = new Date();
            const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
            const items = conversations.filter((item) => {
              const age = start - new Date(new Date(item.updated_at).getFullYear(), new Date(item.updated_at).getMonth(), new Date(item.updated_at).getDate()).getTime();
              if (group === "Today") return age === 0;
              if (group === "Yesterday") return age === 86400000;
              if (group === "Previous 7 days") return age > 86400000 && age <= 7 * 86400000;
              return age > 7 * 86400000;
            });
            if (!items.length) return null;
            return <section className="history-group" key={group}><p className="history-group-label">{group}</p>{items.map((item) => (
              <div className={`conversation-item ${conversation === item.id ? "active" : ""}`} key={item.id}>
                <button className="conversation-open" onClick={() => void openConversation(item.id)} title={item.title}>
                  <strong>{item.title}</strong><small>{item.message_count} messages</small>
                </button>
                <button className="conversation-delete" aria-label={`Delete ${item.title}`} title="Delete conversation" onClick={() => removeConversation(item.id)}>×</button>
              </div>
            ))}</section>;
          })}
        </div>
      </aside>
      {!source && (
        <div
          className="history-resizer"
          role="separator"
          aria-label="Resize conversation history"
          aria-orientation="vertical"
          aria-valuenow={historyWidth}
          aria-valuemin={220}
          aria-valuemax={480}
          aria-valuetext={`${historyWidth} pixels`}
          tabIndex={0}
          onPointerDown={(event) => {
            event.currentTarget.setPointerCapture(event.pointerId);
          }}
          onPointerMove={(event) => {
            if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
            const main = event.currentTarget.parentElement;
            if (!main) return;

            const styles = window.getComputedStyle(main);
            const paddingLeft = Number.parseFloat(styles.paddingLeft) || 0;
            const rect = main.getBoundingClientRect();
            const nextWidth = event.clientX - rect.left - paddingLeft;

            setHistoryWidth(Math.max(220, Math.min(480, nextWidth)));
          }}
          onKeyDown={(event) => {
            if (event.key === "ArrowLeft") {
              event.preventDefault();
              setHistoryWidth((width) => Math.max(220, width - 20));
            } else if (event.key === "ArrowRight") {
              event.preventDefault();
              setHistoryWidth((width) => Math.min(480, width + 20));
            }
          }}
        />
      )}
      <section className="chat-thread">
        {messages.length === 0 && (
          <div>
            <p className="eyebrow">Assistant</p><h1><Heading text="What do you need today?" /></h1>
            {SUGGESTIONS.map((s) => <button key={s} className="outline" onClick={() => send(s)}>{s}</button>)}
          </div>
        )}
        <div aria-live="polite">
          {messages.map((m, i) => (
            <article key={m.id ?? i} className={m.mine ? "mine" : ""}>
              {m.status && <span className={`status ${m.status}`}>{LABELS[m.status] ?? m.status}</span>}
              <p>{m.text}</p>
              {m.citations?.map((c) => <button key={c.number} className="cite" onClick={() => setSource(c)}>[{c.number}] {c.title}</button>)}
            </article>
          ))}
          {busy && <p className="muted">Working on it…</p>}
        </div>
        {error && <p className="error" role="alert">{error} {last && <button className="outline" onClick={() => send(last)}>Retry</button>}</p>}
        {context?.action_id && (
          <div className="slip"><p className="eyebrow">Check before confirming</p><p>{summary}</p>
            <button className="primary" disabled={busy} onClick={() => decide("confirm")}>Confirm</button>
            <button className="outline" disabled={busy} onClick={() => decide("cancel")}>Cancel</button>
          </div>
        )}
        <form onSubmit={(e) => { e.preventDefault(); send(text); }}>
          <input ref={input} aria-label="Message" placeholder="Ask CORPORA anything" maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
          <button className="primary" disabled={busy || !text.trim()}>Send</button>
        </form>
      </section>
      {deleteTarget && <div className="dialog-backdrop" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) setDeleteTarget(undefined); }}><section className="confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="delete-chat-title"><p className="eyebrow">Delete conversation</p><h2 id="delete-chat-title">Delete this conversation?</h2><p>This permanently deletes the saved messages in this conversation.</p><div><button className="outline" onClick={() => setDeleteTarget(undefined)}>Keep conversation</button><button className="danger-button" onClick={() => void confirmRemoveConversation(deleteTarget.id)}>Delete conversation</button></div></section></div>}
      {source && <aside className="source-panel"><button className="outline" onClick={() => setSource(undefined)}>Close</button><h2>{source.title}</h2><p className="eyebrow">{source.source_path}</p><p>{source.excerpt}</p></aside>}
    </main>
  );
}
