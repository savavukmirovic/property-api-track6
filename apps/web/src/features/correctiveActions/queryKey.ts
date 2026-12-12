import type { AuthUser } from "@/lib/bff";

/** Every corrective-actions query starts with this; sign-out removes them all. */
export const CORRECTIVE_ACTIONS_KEY = "corrective-actions";

/** Per lot, per user and per role: a reviewer's answer is never served to anyone else. */
export function correctiveActionsKey(bbl: string, user: AuthUser | undefined): readonly string[] {
  return [CORRECTIVE_ACTIONS_KEY, bbl, user?.id ?? "anonymous", user?.role ?? "anonymous"];
}
