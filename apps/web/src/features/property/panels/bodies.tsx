import type { KeyValueItem } from "@property/ui";
import { KeyValueList } from "@property/ui";

import type { ShapedPropertyProfile } from "@/lib/bff";

export function ownershipRows(profile: ShapedPropertyProfile): KeyValueItem[] {
  if (!profile.ownership) {
    return [];
  }
  return [
    { term: "Owner", value: profile.ownership.name },
    { term: "Source", value: profile.ownership.source },
    { term: "As of", value: profile.ownership.as_of },
  ];
}

export function zoningRows(profile: ShapedPropertyProfile): KeyValueItem[] {
  if (!profile.zoning) {
    return [];
  }
  return [
    { term: "District", value: profile.zoning.district ?? "—" },
    { term: "Built FAR", value: profile.zoning.far_built?.toFixed(2) ?? "—" },
    { term: "Max FAR", value: profile.zoning.far_max?.toFixed(2) ?? "—" },
  ];
}

export function salesRows(profile: ShapedPropertyProfile): KeyValueItem[] {
  return (profile.sales ?? []).slice(0, 8).map((sale) => ({
    term: sale.doc_type,
    value: [
      sale.document_date ?? "undated",
      sale.amount ? `$${sale.amount}` : "amount omitted",
      `grantors: ${sale.grantors.map((g) => g.name).join(", ") || "—"}`,
    ].join(" · "),
  }));
}

export function permitsRows(profile: ShapedPropertyProfile): KeyValueItem[] {
  return (profile.permits ?? []).slice(0, 8).map((permit) => ({
    term: permit.permit_id,
    value: [permit.work_type ?? "work type omitted", permit.status ?? "status omitted", permit.issued_date ?? "undated"].join(
      " · ",
    ),
  }));
}

export function violationsRows(profile: ShapedPropertyProfile): KeyValueItem[] {
  const rows: KeyValueItem[] = [];
  for (const item of profile.violations.dob ?? []) {
    rows.push({
      term: `DOB ${item.violation_id}`,
      value: [item.status ?? "unknown", item.violation_type ?? item.description ?? "—"].join(" · "),
    });
  }
  for (const item of profile.violations.ecb ?? []) {
    rows.push({
      term: `ECB ${item.violation_id}`,
      value: [item.status ?? "unknown", item.description ?? "—"].join(" · "),
    });
  }
  for (const item of profile.violations.hpd ?? []) {
    rows.push({
      term: `HPD ${item.violation_id}`,
      value: [item.status ?? "unknown", item.violation_class ?? "—", item.description ?? "—"].join(" · "),
    });
  }
  return rows.slice(0, 12);
}

export function OwnershipBody({ profile }: { profile: ShapedPropertyProfile }): React.ReactElement {
  return <KeyValueList items={ownershipRows(profile)} />;
}

export function ZoningBody({ profile }: { profile: ShapedPropertyProfile }): React.ReactElement {
  return <KeyValueList items={zoningRows(profile)} />;
}

export function SalesBody({ profile }: { profile: ShapedPropertyProfile }): React.ReactElement {
  return <KeyValueList items={salesRows(profile)} />;
}

export function PermitsBody({ profile }: { profile: ShapedPropertyProfile }): React.ReactElement {
  return <KeyValueList items={permitsRows(profile)} />;
}

export function ViolationsBody({ profile }: { profile: ShapedPropertyProfile }): React.ReactElement {
  return <KeyValueList items={violationsRows(profile)} />;
}