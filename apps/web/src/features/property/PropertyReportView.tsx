"use client";

import type { KeyValueItem } from "@property/ui";
import { FreshnessBadge, Meta, PageContainer, SectionTitle, formatAsOf } from "@property/ui";

import { failedPanelCopy } from "./copy";
import {
  ownershipRows,
  permitsRows,
  salesRows,
  violationsRows,
  zoningRows,
} from "./panels/bodies";
import { useProperty } from "./useProperty";
import styles from "./report.module.css";

type Claim = { text: string; source: string; asOf: string };

function claimValue(value: KeyValueItem["value"]): string {
  return typeof value === "string" || typeof value === "number" ? String(value) : "—";
}

function claimsFromRows(rows: KeyValueItem[], source: string, asOf: string): Claim[] {
  return rows.map((row) => ({
    text: `${row.term}: ${claimValue(row.value)}`,
    source,
    asOf,
  }));
}

export function PropertyReportView({ bbl }: { bbl: string }): React.ReactElement {
  const query = useProperty(bbl);
  const profile = query.data;

  const sections: {
    title: string;
    source: string;
    asOf: string | null;
    claims: Claim[];
    failed?: boolean;
  }[] = [];

  if (profile) {
    const ownAsOf = profile.panels.ownership.asOf ?? profile.composedAt.slice(0, 10);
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
    const zoningAsOf = profile.panels.zoning.asOf ?? ownAsOf;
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
    const salesAsOf = profile.panels.sales.asOf ?? ownAsOf;
    if (profile.sales === null) {
      sections.push({ title: "Sale history", source: "ACRIS", asOf: null, claims: [], failed: true });
    } else if (profile.sales.length === 0) {
      sections.push({
        title: "Sale history",
        source: "ACRIS",
        asOf: salesAsOf,
        claims: [{ text: "No sales on record.", source: "ACRIS", asOf: salesAsOf }],
      });
    } else {
      sections.push({
        title: "Sale history",
        source: "ACRIS",
        asOf: salesAsOf,
        claims: claimsFromRows(salesRows(profile), "ACRIS", salesAsOf),
      });
    }
  }

  return (
    <PageContainer width="profile">
      <div className={styles["report"]}>
      <header className={styles["header"]}>
        <SectionTitle>Due diligence report</SectionTitle>
        <Meta>
          {profile?.address ?? `BBL ${bbl}`} · generated {formatAsOf(new Date().toISOString())}
        </Meta>
      </header>
      {query.isError && (
        <p role="alert" className={styles["failed"]}>
          Not available — could not load the profile at {new Date().toISOString()}
        </p>
      )}
      {sections.map((section) => (
        <section key={section.title} className={styles["section"]}>
          <div className={styles["sectionHead"]}>
            <SectionTitle>{section.title}</SectionTitle>
            {section.asOf && (
              <FreshnessBadge status="loaded" label={`as of ${formatAsOf(section.asOf)}`} />
            )}
          </div>
          {section.failed ? (
            <p className={styles["failed"]}>
              Not available — {failedPanelCopy(section.title.toLowerCase())}
            </p>
          ) : (
            <ul className={styles["claims"]}>
              {section.claims.map((claim) => (
                <li key={claim.text}>
                  {claim.text} — {claim.source}, as of {formatAsOf(claim.asOf)}
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
      {profile && (
        <section className={styles["section"]}>
          <SectionTitle>Risk</SectionTitle>
          <ul className={styles["claims"]}>
            {profile.risk.drivers.map((driver) => (
              <li key={driver.label}>
                {driver.label} — {driver.source}, as of {formatAsOf(profile.composedAt.slice(0, 10))}
              </li>
            ))}
          </ul>
        </section>
      )}
      {profile && (
        <section className={styles["section"]}>
          <SectionTitle>Violations &amp; permits</SectionTitle>
          <ul className={styles["claims"]}>
            {claimsFromRows(
              violationsRows(profile),
              "ECB · HPD · DOB",
              profile.panels.violations.asOf ?? profile.composedAt.slice(0, 10),
            ).map((claim) => (
              <li key={claim.text}>
                {claim.text} — {claim.source}, as of {formatAsOf(claim.asOf)}
              </li>
            ))}
            {claimsFromRows(
              permitsRows(profile),
              "DOB",
              profile.panels.permits.asOf ?? profile.composedAt.slice(0, 10),
            ).map((claim) => (
              <li key={claim.text}>
                {claim.text} — {claim.source}, as of {formatAsOf(claim.asOf)}
              </li>
            ))}
          </ul>
        </section>
      )}
      </div>
    </PageContainer>
  );
}