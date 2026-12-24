import type { ButtonHTMLAttributes } from "react";
import styles from "./Button.module.css";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** primary：主操作；ghost：次要操作。 */
  variant?: "primary" | "ghost";
}

/** 统一按钮。默认 type="button"，避免在表单里误触提交。 */
export function Button({ variant = "primary", className, type = "button", ...rest }: ButtonProps) {
  const cls = [styles.button, styles[variant], className].filter(Boolean).join(" ");
  return <button type={type} className={cls} {...rest} />;
}
