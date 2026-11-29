import type { Component } from "solid-js";

interface ScrimProps {
  open: boolean;
  onClick: () => void;
  class?: string;
}

export const Scrim: Component<ScrimProps> = (props) => (
  <div
    class={[
      "fixed inset-0 bg-black/40 transition-opacity duration-200 z-10",
      props.open
        ? "opacity-100 pointer-events-auto"
        : "opacity-0 pointer-events-none",
      props.class,
    ]
      .filter(Boolean)
      .join(" ")}
    onClick={props.onClick}
  />
);
