import { CircleCheck, Info, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./Callout.module.css";

export type CalloutProps =
  | { variant: "info"; lead?: string; children: ReactNode }
  | { variant: "success"; lead?: string; children: ReactNode }
  | { variant: "caveat"; children: ReactNode }
  | {
      variant: "alert";
      eyebrow?: string;
      title: string;
      children?: ReactNode;
      /** Usually a `Button variant="danger"` retry. */
      action?: ReactNode;
    };

function Lead({ text }: { text: string | undefined }): ReactNode {
  return text ? <strong>{text} </strong> : null;
}

export function Callout(props: CalloutProps): ReactNode {
  switch (props.variant) {
    case "info":
      return (
        <div className={cx(s["callout"], s["info"])}>
          <span aria-hidden className={s["disc"]}>
            <Info />
          </span>
          <p className={s["text"]}>
            <Lead text={props.lead} />
            {props.children}
          </p>
        </div>
      );
    case "success":
      return (
        <div className={cx(s["callout"], s["success"])}>
          <span aria-hidden className={s["icon"]}>
            <CircleCheck />
          </span>
          <p className={s["text"]}>
            <Lead text={props.lead} />
            {props.children}
          </p>
        </div>
      );
    case "caveat":
      return (
        <p className={cx(s["text"], s["caveat"])}>
          <Lead text="Coverage caveat." />
          {props.children}
        </p>
      );
    case "alert":
      return (
        <div role="alert" className={cx(s["callout"], s["alert"])}>
          <span aria-hidden className={s["icon"]}>
            <TriangleAlert />
          </span>
          <div className={s["body"]}>
            {props.eyebrow && <p className={s["eyebrow"]}>{props.eyebrow}</p>}
            <p className={s["title"]}>{props.title}</p>
            {props.children && <p className={s["alertText"]}>{props.children}</p>}
            {props.action && <div className={s["action"]}>{props.action}</div>}
          </div>
        </div>
      );
    default: {
      const unreachable: never = props;
      return unreachable;
    }
  }
}
