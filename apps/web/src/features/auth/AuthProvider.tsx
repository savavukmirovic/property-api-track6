"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import type { AuthUser } from "@/lib/bff";
import { CORRECTIVE_ACTIONS_KEY } from "@/features/correctiveActions/queryKey";
import { login as apiLogin, logout as apiLogout, restoreSession } from "@/lib/api";

type AuthContextValue = {
  user: AuthUser | undefined;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }): React.ReactElement {
  const [user, setUser] = useState<AuthUser | undefined>(undefined);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      const restored = await restoreSession();
      setUser(restored);
      setLoading(false);
    })();
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const result = await apiLogin(email, password);
    setUser(result.user);
  }, []);

  const queryClient = useQueryClient();
  const logout = useCallback(async () => {
    await apiLogout();
    setUser(undefined);
    // A reviewer's drafts must not outlive the session in this tab.
    queryClient.removeQueries({ queryKey: [CORRECTIVE_ACTIONS_KEY] });
  }, [queryClient]);

  const value = useMemo(
    () => ({ user, loading, login, logout }),
    [user, loading, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return value;
}