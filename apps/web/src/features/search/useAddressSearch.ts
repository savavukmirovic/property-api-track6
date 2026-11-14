"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { searchAddresses } from "@/lib/api";

export function useAddressSearch(query: string, enabled: boolean, mode: "autocomplete" | "search") {
  const [debounced, setDebounced] = useState(query);

  useEffect(() => {
    const handle = window.setTimeout(() => setDebounced(query.trim()), 250);
    return () => window.clearTimeout(handle);
  }, [query]);

  return useQuery({
    queryKey: ["search", mode, debounced],
    queryFn: ({ signal }) => searchAddresses(debounced, mode, signal),
    enabled: enabled && debounced.length >= 3,
    placeholderData: (previous) => previous,
  });
}