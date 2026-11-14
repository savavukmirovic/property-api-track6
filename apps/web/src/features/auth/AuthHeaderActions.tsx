"use client";

import { Button, ButtonLink } from "@property/ui";
import { useRouter } from "next/navigation";

import { useAuth } from "./AuthProvider";

export function AuthHeaderActions(): React.ReactElement {
  const { user, loading, logout } = useAuth();
  const router = useRouter();

  if (loading) {
    return <span aria-hidden>…</span>;
  }

  if (!user) {
    return (
      <ButtonLink variant="secondary" href="/login">
        Sign in
      </ButtonLink>
    );
  }

  return (
    <Button
      type="button"
      variant="secondary"
      onClick={() => {
        void (async () => {
          await logout();
          router.push("/");
        })();
      }}
    >
      Sign out
    </Button>
  );
}