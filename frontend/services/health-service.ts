import { apiFetch } from "@/services/api-client";
import type { HealthStatus, ReadinessStatus } from "@/types/health";

export async function fetchHealth(): Promise<HealthStatus> {
  return apiFetch<HealthStatus>("/health");
}

export async function fetchReadiness(): Promise<ReadinessStatus> {
  return apiFetch<ReadinessStatus>("/ready");
}
