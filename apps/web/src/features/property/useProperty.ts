"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchProperty } from "@/lib/api";

export function useProperty(bbl: string) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["property", bbl],
    queryFn: ({ signal }) => fetchProperty(bbl, signal),
    enabled: /^\d{10}$/.test(bbl),
  });
  const refetchFresh = (): void => {
    void (async () => {
      const data = await fetchProperty(bbl, undefined, { refresh: true });
      queryClient.setQueryData(["property", bbl], data);
    })();
  };
  return { ...query, refetchFresh };
}