export interface HealthStatus {
  status: "ok";
  service: string;
  environment: string;
  timestamp: string;
}

export interface DependencyStatus {
  status: "ok" | "unavailable" | "disabled";
  detail?: string | null;
}

export interface ReadinessStatus {
  status: "ready" | "degraded";
  service: string;
  dependencies: Record<string, DependencyStatus>;
  timestamp: string;
}
