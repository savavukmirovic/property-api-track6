"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Button, Callout, Card, TextField } from "@property/ui";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { useAuth } from "./AuthProvider";
import styles from "./login.module.css";

const schema = z.object({
  email: z.string().email(),
  password: z.string().min(1, "Password is required"),
});

type FormValues = z.infer<typeof schema>;

const ALLOWED_PREFIXES = ["/properties/", "/watchlist"] as const;

function safeReturnTo(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.includes("..")) {
    return "/watchlist";
  }
  if (raw === "/" || !ALLOWED_PREFIXES.some((prefix) => raw === prefix || raw.startsWith(prefix))) {
    return "/watchlist";
  }
  return raw;
}

export function LoginForm(): React.ReactElement {
  const { login } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | undefined>(undefined);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema) });

  const onSubmit = handleSubmit(async (values) => {
    setError(undefined);
    try {
      await login(values.email, values.password);
      router.replace(safeReturnTo(params.get("returnTo")));
    } catch {
      setError("Invalid email or password");
    }
  });

  return (
    <main className={styles["main"]}>
      <Card elevated className={styles["card"]}>
        <h1 className={styles["title"]}>Sign in</h1>
        <form onSubmit={onSubmit} className={styles["form"]}>
          <TextField label="Email" autoComplete="email" {...register("email")} />
          {errors.email?.message && (
            <Callout variant="alert" title="Email">
              {errors.email.message}
            </Callout>
          )}
          <TextField
            label="Password"
            type="password"
            autoComplete="current-password"
            {...register("password")}
          />
          {error && (
            <Callout variant="alert" title="Sign in failed">
              {error}
            </Callout>
          )}
          <Button type="submit" variant="primary" size="lg" disabled={isSubmitting}>
            Sign in
          </Button>
        </form>
      </Card>
    </main>
  );
}