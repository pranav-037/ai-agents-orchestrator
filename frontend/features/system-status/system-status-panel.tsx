"use client";

import { Activity, Database, Server, ShieldCheck } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useBackendHealth, useBackendReadiness } from "@/hooks/use-system-health";
import { API_BASE_URL } from "@/services/api-client";

function statusVariant(status?: string) {
  if (status === "ok" || status === "ready") return "success" as const;
  if (status === "disabled") return "outline" as const;
  if (status === "degraded" || status === "unavailable") return "destructive" as const;
  return "warning" as const;
}

export function SystemStatusPanel() {
  const health = useBackendHealth();
  const readiness = useBackendReadiness();

  const dbStatus = readiness.data?.dependencies?.database;
  const redisStatus = readiness.data?.dependencies?.redis;

  return (
    <div className="grid gap-4 md:grid-cols-3">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
          <div>
            <CardTitle className="text-base">Backend API</CardTitle>
            <CardDescription>{API_BASE_URL}</CardDescription>
          </div>
          <Server className="h-5 w-5 text-slate-500" />
        </CardHeader>
        <CardContent>
          {health.isLoading ? (
            <Badge variant="warning">Checking...</Badge>
          ) : health.isError ? (
            <div className="space-y-1">
              <Badge variant="destructive">Unreachable</Badge>
              <p className="text-xs text-red-600">{health.error.message}</p>
            </div>
          ) : (
            <div className="space-y-1">
              <Badge variant={statusVariant(health.data?.status)}>
                {health.data?.status.toUpperCase()}
              </Badge>
              <p className="text-xs text-slate-500">
                Env: {health.data?.environment} · {health.data?.service}
              </p>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
          <div>
            <CardTitle className="text-base">Database Readiness</CardTitle>
            <CardDescription>PostgreSQL / SQLAlchemy</CardDescription>
          </div>
          <Database className="h-5 w-5 text-slate-500" />
        </CardHeader>
        <CardContent>
          {readiness.isLoading ? (
            <Badge variant="warning">Checking...</Badge>
          ) : readiness.isError ? (
            <div className="space-y-1">
              <Badge variant="destructive">Unavailable</Badge>
              <p className="text-xs text-red-600">Readiness check failed</p>
            </div>
          ) : (
            <div className="space-y-1">
              <Badge variant={statusVariant(dbStatus?.status)}>
                {dbStatus?.status?.toUpperCase() ?? "UNKNOWN"}
              </Badge>
              <p className="text-xs text-slate-500">
                {dbStatus?.detail ?? "No detail reported"}
              </p>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
          <div>
            <CardTitle className="text-base">Governance & Cache</CardTitle>
            <CardDescription>Redis & Orchestration</CardDescription>
          </div>
          <ShieldCheck className="h-5 w-5 text-slate-500" />
        </CardHeader>
        <CardContent>
          <div className="space-y-1">
            <Badge variant={statusVariant(redisStatus?.status ?? "disabled")}>
              REDIS: {(redisStatus?.status ?? "disabled").toUpperCase()}
            </Badge>
            <p className="flex items-center gap-1 text-xs text-slate-500">
              <Activity className="h-3.5 w-3.5" />
              Agents scheduled for Phase 5
            </p>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
