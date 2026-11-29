import { splitProps, type Component, type JSX } from "solid-js";

export type ButtonVariant = "default" | "primary" | "danger";
export type ButtonSize = "md" | "lg" | "icon";

export interface ButtonProps
  extends JSX.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  active?: boolean;
}

const BASE =
  "inline-flex items-center gap-1.5 rounded-lg border font-semibold whitespace-nowrap cursor-pointer disabled:opacity-55 disabled:cursor-default";

const SIZE_CLASSES: Record<ButtonSize, string> = {
  md: "h-[34px] px-3 text-[13px]",
  lg: "h-[44px] px-5 text-[15px]",
  icon: "h-[34px] w-[34px] p-0 justify-center",
};

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  default:
    "border-border bg-surface text-ink hover:not-disabled:bg-surface-alt",
  primary:
    "border-accent bg-accent text-on-accent hover:not-disabled:brightness-[1.08]",
  danger:
    "border-[color-mix(in_srgb,var(--err)_40%,var(--line))] bg-surface text-err hover:not-disabled:bg-err-soft",
};

const ACTIVE_CLASS =
  "border-accent bg-accent-soft text-accent hover:not-disabled:bg-accent-soft hover:not-disabled:brightness-[0.97]";

export const Button: Component<ButtonProps> = (props) => {
  const [local, rest] = splitProps(props, [
    "variant",
    "size",
    "active",
    "class",
    "type",
  ]);

  const cls = () =>
    [
      BASE,
      SIZE_CLASSES[local.size ?? "md"],
      local.active
        ? ACTIVE_CLASS
        : VARIANT_CLASSES[local.variant ?? "default"],
      local.class,
    ]
      .filter(Boolean)
      .join(" ");

  return <button type={local.type ?? "button"} class={cls()} {...rest} />;
};
