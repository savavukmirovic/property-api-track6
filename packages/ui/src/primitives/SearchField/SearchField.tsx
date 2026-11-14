import { Search } from "lucide-react";
import { forwardRef, useId } from "react";
import type { InputHTMLAttributes } from "react";

import { cx } from "../../lib/cx";
import s from "./SearchField.module.css";

export type SearchFieldProps = Omit<
  InputHTMLAttributes<HTMLInputElement>,
  "className" | "type" | "autoComplete"
> & {
  /** Always visible. A placeholder is not a label. */
  label: string;
  hint?: string;
  density?: "web" | "mobile";
  className?: string | undefined;
};

export const SearchField = forwardRef<HTMLInputElement, SearchFieldProps>(function SearchField(
  { label, hint, density = "web", className, id, ...rest },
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
      <div className={s["box"]}>
        <span aria-hidden className={s["icon"]}>
          <Search />
        </span>
        <input
          ref={ref}
          id={inputId}
          type="search"
          autoComplete="off"
          aria-describedby={hintId}
          className={s["input"]}
          {...rest}
        />
      </div>
      {hint && (
        <p id={hintId} className={s["hint"]}>
          {hint}
        </p>
      )}
    </div>
  );
});
