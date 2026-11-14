import { Bookmark, Printer } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import { Button, ButtonLink } from "../../primitives/Button/Button";
import { PageTitle } from "../../primitives/Text/Text";
import type { MatchType } from "../MatchRow/MatchRow";
import s from "./PropertyHeader.module.css";

export type PropertyHeaderProps = {
  address: string;
  borough: string;
  bbl: string;
  bin?: string;
  matchType?: MatchType;
  backHref: string;
  reportHref: string;
  onSave: () => void;
};

const QUALITY: Record<MatchType, string> = {
  exact: "Exact match",
  fallback: "Fallback match",
};

export function PropertyHeader({
  address,
  borough,
  bbl,
  bin,
  matchType,
  backHref,
  reportHref,
  onSave,
}: PropertyHeaderProps): ReactNode {
  return (
    <header className={s["header"]}>
      <div className={s["main"]}>
        <Link href={backHref} className={s["back"]}>
          ← Back to search
        </Link>
        <PageTitle>{address}</PageTitle>
        <p className={s["meta"]}>
          {borough} · BBL {bbl}
          {bin && ` · BIN ${bin}`}
          {matchType && (
            <>
              {" · "}
              <span className={cx(s["quality"], s[matchType])}>{QUALITY[matchType]}</span>
            </>
          )}
        </p>
      </div>
      <div className={s["actions"]}>
        <Button variant="secondary" icon={<Bookmark />} onClick={onSave}>
          Save to watchlist
        </Button>
        <ButtonLink variant="primary" href={reportHref} icon={<Printer />}>
          Printable report
        </ButtonLink>
      </div>
    </header>
  );
}
