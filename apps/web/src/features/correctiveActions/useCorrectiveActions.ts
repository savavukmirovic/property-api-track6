"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useAuth } from "@/features/auth/AuthProvider";
import { fetchCorrectiveActions, requestDraft, submitReview } from "@/lib/api";
import type { ReviewRequest } from "@/lib/bff";

import { correctiveActionsKey } from "./queryKey";
import { isActive } from "./state";

const POLL_MS = 5_000;

export function useCorrectiveActions(bbl: string) {
  const { user, loading } = useAuth();
  const queryClient = useQueryClient();
  const queryKey = correctiveActionsKey(bbl, user);
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => fetchCorrectiveActions(bbl, signal),
    // Wait for the session: asking first would show the public answer to a reviewer.
    enabled: !loading && /^\d{10}$/.test(bbl),
    staleTime: 0,
    refetchInterval: (current) => {
      const data = current.state.data;
      return data && "run" in data && isActive(data.run) ? POLL_MS : false;
    },
  });
  const refresh = (): Promise<void> => queryClient.invalidateQueries({ queryKey });
  const generate = useMutation({
    mutationFn: () => requestDraft(bbl),
    onSettled: refresh,
  });
  const review = useMutation({
    mutationFn: ({ reportId, body }: { reportId: number; body: ReviewRequest }) =>
      submitReview(bbl, reportId, body),
    onSettled: refresh,
  });
  return { query, generate, review, user };
}
