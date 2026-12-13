"use client";

import { useQuery } from "@tanstack/react-query";

import { fetchHealth, fetchReadiness } from "@/services/health-service";

export function useBackendHealth() {
  return useQuery({
    queryKey: ["backend", "health"],
    queryFn: fetchHealth,
    retry: 1,
    refetchInterval: 15000,
  });
}

export function useBackendReadiness() {
  return useQuery({
    queryKey: ["backend", "readiness"],
    queryFn: fetchReadiness,
    retry: 1,
    refetchInterval: 15000,
  });
}
