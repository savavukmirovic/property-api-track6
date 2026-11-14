"use client";

import { useQuery } from "@tanstack/react-query";

import { fetchProperty } from "@/lib/api";

export function useProperty(bbl: string) {
  return useQuery({
    queryKey: ["property", bbl],
    queryFn: ({ signal }) => fetchProperty(bbl, signal),
    enabled: /^\d{10}$/.test(bbl),
  });
}