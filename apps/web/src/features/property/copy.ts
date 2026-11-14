export function emptyPanelCopy(thing: string, source: string, asOf: string): string {
  return `No ${thing} on record for this BBL. Checked against ${source} as of ${asOf}.`;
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