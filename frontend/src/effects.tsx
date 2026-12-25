import { useEffect, useState } from "react";

/** Cursor spotlight (after React Bits SpotlightCard), one delegated listener. */
export function useSpotlight() {
  useEffect(() => {
    const move = (e: PointerEvent) => {
      const el = (e.target as Element).closest?.<HTMLElement>(".app .panel, .app .meter, .app .balances > div, .app .entry");
      if (!el) return;
      const r = el.getBoundingClientRect();
      el.style.setProperty("--mx", `${e.clientX - r.left}px`);
      el.style.setProperty("--my", `${e.clientY - r.top}px`);
    };
    window.addEventListener("pointermove", move, { passive: true });
    return () => window.removeEventListener("pointermove", move);
  }, []);
}

export function CountUp({ to }: { to: number }) {
  const still = !window.matchMedia || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [value, setValue] = useState(still ? to : 0);
  useEffect(() => {
    if (still) return setValue(to);
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, Math.max(0, (now - start) / 700));
      setValue(t === 1 ? to : Math.round(to * (1 - (1 - t) ** 3)));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [to, still]);
  return <>{value}</>;
}
