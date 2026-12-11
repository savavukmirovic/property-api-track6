"use client";

import type { KeyValueItem } from "@property/ui";
import { Callout, FreshnessBadge, Meta, PageContainer, SectionTitle, formatAsOf } from "@property/ui";

import { PrintCorrectiveActions } from "@/features/correctiveActions/PrintCorrectiveActions";

import { failedPanelCopy } from "./copy";
import {
  ownershipRows,
  permitsRows,
  salesRows,
  violationsRows,
  zoningRows,
} from "./panels/bodies";
import { useProperty } from "./useProperty";
import { violationsSourcesFailed } from "./violationsState";
import styles from "./report.module.css";

type Claim = { text: string; source: string; asOf: string | null };

function claimValue(value: KeyValueItem["value"]): string {
  return typeof value === "string" || typeof value === "number" ? String(value) : "—";
}

function claimsFromRows(rows: KeyValueItem[], source: string, asOf: string | null): Claim[] {
  return rows.map((row) => ({
    text: `${row.term}: ${claimValue(row.value)}`,
    source,
    asOf,
  }));
}

export function PropertyReportView({ bbl }: { bbl: string }): React.ReactElement {
  const { data: profile, isError } = useProperty(bbl);

  const sections: {
    title: string;
    source: string;
    asOf: string | null;
    claims: Claim[];
    failed?: boolean;
    caveat?: string;
  }[] = [];

  const saleCaveat =
    "Co-op transfers are absent from ACRIS, and condo unit sales sit on unit lots. Treat sale history as incomplete.";

  if (profile) {
    const ownAsOf = profile.panels.ownership.asOf;
    if (profile.ownership) {
      sections.push({
        title: "Ownership",
        source: "PLUTO · ACRIS",
        asOf: ownAsOf,
        claims: claimsFromRows(ownershipRows(profile), "PLUTO · ACRIS", ownAsOf),
      });
    } else {
      sections.push({
        title: "Ownership",
        source: "PLUTO · ACRIS",
        asOf: null,
        claims: [],
        failed: true,
      });
    }
    const zoningAsOf = profile.panels.zoning.asOf;
    if (profile.zoning) {
      sections.push({
        title: "Zoning",
        source: "PLUTO",
        asOf: zoningAsOf,
        claims: claimsFromRows(zoningRows(profile), "PLUTO", zoningAsOf),
      });
    } else {
      sections.push({ title: "Zoning", source: "PLUTO", asOf: null, claims: [], failed: true });
    }
    const salesAsOf = profile.panels.sales.asOf;
    if (profile.sales === null) {
      sections.push({ title: "Sale history", source: "ACRIS", asOf: null, claims: [], failed: true });
    } else if (profile.sales.length === 0) {
      sections.push({
        title: "Sale history",
        source: "ACRIS",
        asOf: salesAsOf,
        caveat: saleCaveat,
        claims: [
          {
            text: "No sales on record.",
            source: "ACRIS",
            asOf: salesAsOf,
          },
        ],
      });
    } else {
      sections.push({
        title: "Sale history",
        source: "ACRIS",
        asOf: salesAsOf,
        caveat: saleCaveat,
        claims: claimsFromRows(salesRows(profile), "ACRIS", salesAsOf),
      });
    }
    const permitsAsOf = profile.panels.permits.asOf;
    if (profile.permits === null) {
      sections.push({ title: "Permits", source: "DOB", asOf: null, claims: [], failed: true });
    } else if (profile.permits.length === 0) {
      sections.push({
        title: "Permits",
        source: "DOB",
        asOf: permitsAsOf,
        claims: [{ text: "No permits on record.", source: "DOB", asOf: permitsAsOf }],
      });
    } else {
      sections.push({
        title: "Permits",
        source: "DOB",
        asOf: permitsAsOf,
        claims: claimsFromRows(permitsRows(profile), "DOB", permitsAsOf),
      });
    }
    const violationsAsOf = profile.panels.violations.asOf;
    if (violationsSourcesFailed(profile.violations)) {
      sections.push({
        title: "Violations",
        source: "ECB · HPD · DOB",
        asOf: null,
        claims: [],
        failed: true,
      });
    } else if (
      (profile.violations.dob?.length ?? 0) +
        (profile.violations.ecb?.length ?? 0) +
        (profile.violations.hpd?.length ?? 0) ===
      0
    ) {
      sections.push({
        title: "Violations",
        source: "ECB · HPD · DOB",
        asOf: violationsAsOf,
        claims: [{ text: "No violations on record.", source: "ECB · HPD · DOB", asOf: violationsAsOf }],
      });
    } else {
      sections.push({
        title: "Violations",
        source: "ECB · HPD · DOB",
        asOf: violationsAsOf,
        claims: claimsFromRows(violationsRows(profile), "ECB · HPD · DOB", violationsAsOf),
      });
    }
  }

  const riskAsOf = profile?.panels.violations.asOf ?? null;

  return (
    <PageContainer width="profile">
      <div className={styles["report"]}>
        <header className={styles["header"]}>
          <SectionTitle>Due diligence report</SectionTitle>
          <Meta>
            {profile?.address ?? `BBL ${bbl}`} · generated {formatAsOf(new Date().toISOString())}
          </Meta>
        </header>
        {isError && (
          <p role="alert" className={styles["failed"]}>
            Not available — could not load the profile at {new Date().toISOString()}
          </p>
        )}
        {sections.map((section) => (
          <section key={section.title} className={styles["section"]}>
            <div className={styles["sectionHead"]}>
              <SectionTitle>{section.title}</SectionTitle>
              {section.asOf ? (
                <FreshnessBadge status="loaded" label={`as of ${formatAsOf(section.asOf)}`} />
              ) : section.failed ? (
                <FreshnessBadge status="failed" label="could not load" />
              ) : null}
            </div>
            {section.failed ? (
              <p className={styles["failed"]}>
                Not available — {failedPanelCopy(section.title.toLowerCase())}
              </p>
            ) : (
              <>
                <ul className={styles["claims"]}>
                  {section.claims.map((claim) => (
                    <li key={claim.text}>
                      {claim.text} — {claim.source}
                      {claim.asOf ? `, as of ${formatAsOf(claim.asOf)}` : " (source date not reported)"}
                    </li>
                  ))}
                </ul>
                {section.caveat ? <Callout variant="caveat">{section.caveat}</Callout> : null}
              </>
            )}
          </section>
        ))}
        {profile && (
          <section className={styles["section"]}>
            <div className={styles["sectionHead"]}>
              <SectionTitle>Risk</SectionTitle>
              {profile.risk.band !== "unknown" && riskAsOf ? (
                <FreshnessBadge status="loaded" label={`as of ${formatAsOf(riskAsOf)}`} />
              ) : null}
            </div>
            {profile.risk.band === "unknown" ? (
              <p className={styles["failed"]}>
                Not available — risk score could not be computed because one or more violation sources failed.
              </p>
            ) : (
              <ul className={styles["claims"]}>
                <li>
                  Score {profile.risk.score} of 100 ({profile.risk.band})
                  {riskAsOf ? ` — as of ${formatAsOf(riskAsOf)}` : ""}
                </li>
                {profile.risk.drivers.map((driver) => (
                  <li key={driver.label}>
                    {driver.label} — {driver.source}
                    {riskAsOf ? `, as of ${formatAsOf(riskAsOf)}` : ""}
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
        {profile && profile.coverageCaveats.length > 0 ? (
          <section className={styles["section"]}>
            <SectionTitle>Coverage notes</SectionTitle>
            <ul className={styles["claims"]}>
              {profile.coverageCaveats.map((caveat) => (
                <li key={caveat}>{caveat}</li>
              ))}
            </ul>
          </section>
        ) : null}
        <PrintCorrectiveActions bbl={bbl} />
      </div>
    </PageContainer>
  );
}