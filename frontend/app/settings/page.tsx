"use client";

import { useQuery } from "@tanstack/react-query";
import { Cpu, Globe, Shield, Wrench } from "lucide-react";

import { useAuth } from "@/components/auth/auth-context";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useBackendReadiness } from "@/hooks/use-system-health";
import { statusBadgeVariant } from "@/lib/format";
import { fetchSystemOverview } from "@/services/nexus-api";

export default function SettingsPage() {
  const { user } = useAuth();
  const overviewQuery = useQuery({
    queryKey: ["system", "overview"],
    queryFn: fetchSystemOverview,
  });
  const readinessQuery = useBackendReadiness();

  const overview = overviewQuery.data;

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Settings & Configuration</h1>
        <p className="text-xs text-slate-400">
          Model gateway status, external integration health, user profile, and permitted tools.
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Shield className="h-4 w-4 text-sky-400" />
              User Profile
            </CardTitle>
            <CardDescription>Authenticated identity & RBAC permissions</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <div className="flex justify-between">
              <span className="text-slate-400">Name</span>
              <span className="text-slate-100">{user?.full_name}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Email</span>
              <span className="text-slate-100">{user?.email}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Role</span>
              <Badge variant="info">{user?.role}</Badge>
            </div>
            <div className="pt-2">
              <div className="mb-1.5 text-slate-400">Permissions</div>
              <div className="flex flex-wrap gap-1">
                {user?.permissions.map((perm) => (
                  <Badge key={perm} variant="outline">
                    {perm}
                  </Badge>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Cpu className="h-4 w-4 text-emerald-400" />
              Model Configuration
            </CardTitle>
            <CardDescription>Provider-independent LLM gateway</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <div className="flex justify-between">
              <span className="text-slate-400">Provider</span>
              <Badge variant="info">{overview?.llm.provider ?? "—"}</Badge>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Reasoning Model</span>
              <span className="font-mono text-slate-200">
                {overview?.llm.reasoning_model ?? "—"}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Fast Model</span>
              <span className="font-mono text-slate-200">{overview?.llm.fast_model ?? "—"}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Timeout</span>
              <span className="text-slate-200">{overview?.llm.timeout_seconds ?? "—"}s</span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Globe className="h-4 w-4 text-amber-400" />
              Integration Health
            </CardTitle>
            <CardDescription>Connected platform services</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <div className="flex justify-between">
              <span className="text-slate-400">Database</span>
              <Badge
                variant={statusBadgeVariant(readinessQuery.data?.dependencies?.database?.status)}
              >
                {readinessQuery.data?.dependencies?.database?.status ?? "checking"}
              </Badge>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Nexus Knowledge</span>
              <Badge variant={overview?.integrations.nexus_knowledge_configured ? "success" : "warning"}>
                {overview?.integrations.nexus_knowledge_configured ? "Configured" : "No API Key"}
              </Badge>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Email Provider</span>
              <Badge variant="outline">{overview?.integrations.email_provider ?? "—"}</Badge>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Ticket Provider</span>
              <Badge variant="outline">{overview?.integrations.ticket_provider ?? "—"}</Badge>
            </div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Wrench className="h-4 w-4 text-sky-400" />
            Registered Tools (Filtered by Your Permissions)
          </CardTitle>
          <CardDescription>
            Backend RBAC enforces tool availability regardless of UI visibility
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid gap-3 md:grid-cols-2">
            {overview?.tools.map((tool) => (
              <div
                key={tool.name}
                className="rounded-xl border border-[#1e2636] bg-[#0b0f17] p-3 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-slate-100">{tool.name}</span>
                  <div className="flex items-center gap-1.5">
                    {tool.requires_approval && <Badge variant="warning">Approval</Badge>}
                    <Badge variant={tool.permitted ? "success" : "destructive"}>
                      {tool.permitted ? "Permitted" : "Restricted"}
                    </Badge>
                  </div>
                </div>
                <p className="mt-1 text-slate-400">{tool.description}</p>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
