import { forwardRef, useId } from "react";
import type { InputHTMLAttributes } from "react";

import { cx } from "../../lib/cx";
import s from "./TextField.module.css";

export type TextFieldProps = Omit<InputHTMLAttributes<HTMLInputElement>, "className"> & {
  /** Always visible. A placeholder is not a label. */
  label: string;
  hint?: string;
  density?: "web" | "mobile";
  className?: string | undefined;
};

export const TextField = forwardRef<HTMLInputElement, TextFieldProps>(function TextField(
  { label, hint, density = "web", className, id, type = "text", ...rest },
  ref,
) {
  const generated = useId();
  const inputId = id ?? generated;
  const hintId = hint ? `${inputId}-hint` : undefined;
  return (
    <div className={cx(s["field"], density === "mobile" && s["mobile"], className)}>
      <label htmlFor={inputId} className={s["label"]}>
        {label}
      </label>
      <input
        ref={ref}
        id={inputId}
        type={type}
        aria-describedby={hintId}
        className={s["input"]}
        {...rest}
      />
      {hint && (
        <p id={hintId} className={s["hint"]}>
          {hint}
        </p>
      )}
    </div>
  );
});
