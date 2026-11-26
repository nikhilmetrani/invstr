import type { ButtonHTMLAttributes, ComponentPropsWithRef } from "react";
import Icon, { type IconName } from "../Icon";

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  kind?: "primary" | "secondary" | "quiet" | "danger";
  size?: "md" | "sm";
  icon?: IconName;
  block?: boolean;
};

export function Button({ kind = "secondary", size = "md", icon, block, className, type = "button", children, ...rest }: ButtonProps) {
  const cls = ["btn", `btn-${kind}`, size === "sm" && "btn-sm", block && "btn-block", className].filter(Boolean).join(" ");
  return (
    <button type={type} className={cls} {...rest}>
      {icon && <Icon name={icon} />}
      {children}
    </button>
  );
}

export type IconButtonProps = Omit<ComponentPropsWithRef<"button">, "children"> & { icon: IconName; label: string };

export function IconButton({ icon, label, className, type = "button", ...rest }: IconButtonProps) {
  return (
    <button type={type} className={["btn", "btn-icon", className].filter(Boolean).join(" ")} aria-label={label} {...rest}>
      <Icon name={icon} />
    </button>
  );
}
