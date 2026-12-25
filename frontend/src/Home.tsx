import type { Me } from "./api";

const words = (s: string) => s.replaceAll("_", " ");
export const initials = (name: string) => name.split(" ").map((w) => w[0]).join("").slice(0, 2);

export function Banner({ me }: { me: Me }) {
  const hour = new Date().getHours();
  return (
    <section className="banner">
      <span className="avatar" aria-hidden>{initials(me.full_name)}</span>
      <div>
        <p className="eyebrow">{hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening"}</p>
        <h1>{me.full_name}</h1>
        {[me.department, ...me.roles].map((t, i) => <span key={i} className="chip">{words(t)}</span>)}
      </div>
      <p className="date">{new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</p>
    </section>
  );
}
