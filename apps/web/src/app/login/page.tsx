import { Suspense } from "react";

import { LoginForm } from "@/features/auth/LoginForm";

export default function LoginPage(): React.ReactElement {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}