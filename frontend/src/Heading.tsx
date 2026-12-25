import ParticleText from "./ParticleText";

/** Particle lettering sized by an invisible copy of the text, so it aligns like normal type. */
export default function Heading({ text, size = 1.3 }: { text: string; size?: number }) {
  return (
    <span className="ph">
      <span className="ph-size" aria-hidden="true">{text}</span>
      <ParticleText text={text} fontSize="1em" fontWeight={600} particleSize={size} density={1}
        color="#eef7f1" highlightColor="#75dca0" scatter={60} gatherDuration={1100} stagger={260}
        pointerRepel={18} repelRadius={60} idleDrift={0} glow />
    </span>
  );
}
