export type AsOfStyle = "day" | "month" | "short";

const OPTIONS: Record<AsOfStyle, Intl.DateTimeFormatOptions> = {
  day: { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" },
  month: { month: "short", year: "numeric", timeZone: "UTC" },
  short: { day: "numeric", month: "short", timeZone: "UTC" },
};

/**
 * The one date formatter for freshness copy: "12 Aug 2026" (day), "Aug 2026" (month),
 * "12 Aug" (short). Input is an ISO date or timestamp from the BFF. A value that does
 * not parse is returned unchanged rather than hidden.
 */
export function formatAsOf(iso: string, style: AsOfStyle = "day"): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  const parts = new Intl.DateTimeFormat("en-US", OPTIONS[style]).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes): string =>
    parts.find((p) => p.type === type)?.value ?? "";
  return [part("day"), part("month"), part("year")].filter(Boolean).join(" ");
}
