import { useEffect, useState } from "react";
import { api } from "./api";

export type Note = { id: string; title: string; body: string; created_at: string };

export default function News() {
  const [notes, setNotes] = useState<Note[]>([]);
  useEffect(() => { api<Note[]>("/announcements").then(setNotes).catch(() => {}); }, []);
  if (notes.length === 0) return null;
  return (
    <section className="panel news">
      <h2>Announcements</h2>
      {notes.slice(0, 3).map((n) => (
        <div key={n.id}><strong>{n.title}</strong> <small className="muted">{new Date(n.created_at).toLocaleDateString()}</small><p className="prose">{n.body}</p></div>
      ))}
    </section>
  );
}
