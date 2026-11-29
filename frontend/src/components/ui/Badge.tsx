import { splitProps, type Component, type JSX } from "solid-js";

export type Tone = "accent" | "ok" | "warn" | "info" | "err" | "muted";

const BADGE_TONES: Record<Tone, string> = {
  accent: "bg-accent text-on-accent",
  ok: "bg-ok-soft text-ok",
  warn: "bg-warn-soft text-warn",
  info: "bg-info-soft text-info",
  err: "bg-err-soft text-err",
  muted: "",
};

const PILL_TONES: Record<Tone, string> = {
  accent: "bg-accent-soft text-accent",
  ok: "bg-ok-soft text-ok",
  warn: "bg-warn-soft text-warn",
  info: "bg-info-soft text-info",
  err: "bg-err-soft text-err",
  muted: "bg-surface-alt text-muted",
};

interface ToneProps extends JSX.HTMLAttributes<HTMLSpanElement> {
  tone?: Tone;
}

export const Badge: Component<ToneProps> = (props) => {
  const [local, rest] = splitProps(props, ["tone", "class"]);
  const cls = () =>
    [
      "inline-flex items-center justify-center min-w-[22px] h-5 px-[7px] rounded-full text-[11px] font-bold whitespace-nowrap",
      BADGE_TONES[local.tone ?? "muted"],
      local.class,
    ]
      .filter(Boolean)
      .join(" ");
  return <span class={cls()} {...rest} />;
};

export const StatusPill: Component<ToneProps> = (props) => {
  const [local, rest] = splitProps(props, ["tone", "class"]);
  const cls = () =>
    [
      "flex-none text-[11.5px] font-[650] px-[9px] py-[3px] rounded-full inline-flex gap-[5px] items-center",
      PILL_TONES[local.tone ?? "muted"],
      local.class,
    ]
      .filter(Boolean)
      .join(" ");
  return <span class={cls()} {...rest} />;
};
