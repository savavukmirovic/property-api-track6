export function emptyPanelCopy(thing: string, source: string, asOf: string | null): string {
  if (asOf) {
    return `No ${thing} on record for this BBL. Checked against ${source} as of ${asOf}.`;
  }
  return `No ${thing} on record for this BBL. Checked against ${source} (source did not report an as-of date).`;
}

export function failedPanelCopy(thing: string): string {
  return `We could not load ${thing}. This is not the same as “no ${thing}” — don’t rely on this section until it loads.`;
}

export function failedApiCopy(thing: string): string {
  return `We could not load ${thing} — the Property API is unreachable. This is not an empty record.`;
}

export function profileNotFoundCopy(thing: string): string {
  return `No property profile for this BBL — we have no ${thing} on record here. This is not the same as an empty section.`;
}