import type { components } from "@property/shared";

type Violations = components["schemas"]["Violations"];

/** True when any violation source failed (null). Not the same as an empty record. */
export function violationsSourcesFailed(violations: Violations): boolean {
  return violations.dob === null || violations.ecb === null || violations.hpd === null;
}

/** True only when every source answered and the combined list is empty. */
export function violationsSourcesEmpty(violations: Violations): boolean {
  if (violationsSourcesFailed(violations)) {
    return false;
  }
  return (
    (violations.dob?.length ?? 0) + (violations.ecb?.length ?? 0) + (violations.hpd?.length ?? 0) === 0
  );
}