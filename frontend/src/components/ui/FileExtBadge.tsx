import type { Component } from "solid-js";

interface FileExtBadgeProps {
  label: string;
  color: string;
}

export const FileExtBadge: Component<FileExtBadgeProps> = (props) => (
  <span
    class="flex-none w-9 h-9 rounded-lg grid place-items-center text-[9.5px] font-bold"
    style={{
      color: `color-mix(in srgb, ${props.color} 75%, var(--ink))`,
      background: `color-mix(in srgb, ${props.color} 15%, transparent)`,
    }}
  >
    {props.label}
  </span>
);
