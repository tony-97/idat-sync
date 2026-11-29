import type { Component } from "solid-js";

interface ProgressBarProps {
  percent?: number | null;
  indeterminate?: boolean;
  class?: string;
}

export const ProgressBar: Component<ProgressBarProps> = (props) => (
  <div
    class={["h-1.5 rounded-[9px] bg-border overflow-hidden", props.class]
      .filter(Boolean)
      .join(" ")}
  >
    <span
      class={`block h-full bg-accent rounded-[9px] transition-[width] duration-120 ease-linear${
        props.indeterminate ? " w-[40%] animate-indet" : ""
      }`}
      style={
        props.indeterminate ? undefined : { width: `${props.percent ?? 0}%` }
      }
    />
  </div>
);
