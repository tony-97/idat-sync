import { Show, type Component } from "solid-js";
import { Icon } from "../Icons";

export type CheckState = "off" | "on" | "mix";

interface CheckboxProps {
  state: CheckState;
  title?: string;
  disabled?: boolean;
  onClick?: () => void;
}

export const Checkbox: Component<CheckboxProps> = (props) => {
  const active = () => props.state === "on" || props.state === "mix";
  return (
    <button
      type="button"
      class="flex-none w-8 h-9 grid place-items-center group cursor-pointer"
      title={props.title}
      disabled={props.disabled}
      onClick={props.onClick}
    >
      <i
        class={`w-[18px] h-[18px] rounded-[5px] border-[1.5px] grid place-items-center text-on-accent not-italic group-hover:border-accent ${
          active() ? "bg-accent border-accent" : "border-muted"
        }`}
      >
        <Show when={props.state === "on"}>
          <Icon name="check" size={12} />
        </Show>
        <Show when={props.state === "mix"}>
          <span class="block w-2 h-0.5 rounded-[2px] bg-on-accent" />
        </Show>
      </i>
    </button>
  );
};
