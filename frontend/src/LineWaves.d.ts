import type { CSSProperties } from "react";
type Options = Partial<Record<"speed" | "lineCount" | "lineWidth" | "glow" | "opacity" | "edgeFade" | "brightness" | "rotation", number>>
  & Partial<Record<"color1" | "color2" | "color3" | "className", string>>
  & { clickRipple?: boolean; intro?: boolean; enableMouseInteraction?: boolean; style?: CSSProperties };
export default function LineWaves(props: Options): JSX.Element;
