"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Bell,
  Bot,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquareText,
  Settings,
  ShieldCheck,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";

import { useAuth } from "@/components/auth/auth-context";
import { Badge } from "@/components/ui/badge";
import { useBackendHealth, useBackendReadiness } from "@/hooks/use-system-health";
import { cn } from "@/lib/utils";
import { fetchApprovals } from "@/services/nexus-api";

const NAV_ITEMS = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/workspace", label: "AI Workspace", icon: MessageSquareText },
  { href: "/monitor", label: "Execution Monitor", icon: Activity },
  { href: "/approvals", label: "Approval Centre", icon: CheckSquare, hasBadge: true },
  { href: "/history", label: "Execution History", icon: History },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { user, logout } = useAuth();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);

  const health = useBackendHealth();
  const readiness = useBackendReadiness();
  const pendingApprovalsQuery = useQuery({
    queryKey: ["approvals", "pending"],
    queryFn: () => fetchApprovals("pending"),
    refetchInterval: 15000,
  });

  const pendingCount = pendingApprovalsQuery.data?.length ?? 0;
  const dbStatus = readiness.data?.dependencies?.database?.status;

  return (
    <div className="flex min-h-screen bg-[#0b0f17] text-slate-100">
      {/* Mobile overlay */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex flex-col border-r border-[#1e2636] bg-[#0f141e] transition-all duration-200 lg:static",
          collapsed ? "w-16" : "w-60",
          mobileOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0"
        )}
      >
        <div className="flex h-14 items-center justify-between border-b border-[#1e2636] px-4">
          <Link href="/" className="flex items-center gap-2.5 overflow-hidden">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-sky-500/15 text-sky-400">
              <Bot className="h-4 w-4" />
            </div>
            {!collapsed && (
              <div className="truncate">
                <span className="text-sm font-semibold tracking-tight text-slate-100">
                  Nexus Agents
                </span>
              </div>
            )}
          </Link>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="hidden rounded-md p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100 lg:inline-flex"
            aria-label="Toggle sidebar"
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
        </div>

        <nav className="flex-1 space-y-1 p-2.5">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={cn(
                  "flex items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                  active
                    ? "bg-sky-500/15 text-sky-300 border border-sky-500/30"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-100 border border-transparent"
                )}
              >
                <span className="flex items-center gap-3 truncate">
                  <Icon className="h-4 w-4 shrink-0" />
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </span>
                {!collapsed && item.hasBadge && pendingCount > 0 && (
                  <span className="rounded-full bg-amber-500/20 px-1.5 py-0.5 text-[11px] font-semibold text-amber-300">
                    {pendingCount}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>

        {/* System Health Widget (inspired by reference image) */}
        {!collapsed && (
          <div className="m-3 rounded-xl border border-[#232d3f] bg-[#131924] p-3 text-xs">
            <div className="mb-2 flex items-center justify-between">
              <span className="flex items-center gap-1.5 font-medium text-slate-200">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                System Health
              </span>
              <span
                className={cn(
                  "h-2 w-2 rounded-full",
                  health.isError ? "bg-rose-400" : "bg-emerald-400"
                )}
              />
            </div>
            <div className="space-y-1.5 text-[11px]">
              <div className="flex items-center justify-between">
                <span className="text-slate-400">API Health</span>
                <span className={health.isError ? "text-rose-400" : "text-emerald-400"}>
                  {health.isError ? "Unreachable" : "Healthy"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-400">Database</span>
                <span className={dbStatus === "ok" ? "text-emerald-400" : "text-amber-400"}>
                  {dbStatus === "ok" ? "Connected" : "Checking"}
                </span>
              </div>
            </div>
          </div>
        )}
      </aside>

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Bar */}
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-[#1e2636] bg-[#0f141e]/95 px-4 backdrop-blur lg:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-md p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-100 lg:hidden"
              aria-label="Open menu"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="text-sm font-medium text-slate-200">
              {NAV_ITEMS.find((n) => n.href === pathname)?.label ?? "Nexus Agents"}
            </div>
          </div>

          <div className="flex items-center gap-3">
            <Link
              href="/approvals"
              className="relative rounded-lg border border-[#232d3f] bg-[#131924] p-2 text-slate-300 hover:bg-slate-800"
              title="Pending approvals"
            >
              <Bell className="h-4 w-4" />
              {pendingCount > 0 && (
                <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-500 px-1 text-[10px] font-bold text-slate-950">
                  {pendingCount}
                </span>
              )}
            </Link>

            <div className="relative">
              <button
                type="button"
                onClick={() => setProfileOpen((p) => !p)}
                className="flex items-center gap-2.5 rounded-lg border border-[#232d3f] bg-[#131924] px-2.5 py-1.5 text-left hover:bg-slate-800"
              >
                <div className="flex h-6 w-6 items-center justify-center rounded-full bg-sky-500/20 text-xs font-semibold text-sky-300">
                  {user?.full_name?.slice(0, 1).toUpperCase() ?? "U"}
                </div>
                <div className="hidden text-xs sm:block">
                  <div className="font-medium text-slate-100">{user?.full_name}</div>
                  <div className="text-[11px] text-slate-400">{user?.role}</div>
                </div>
              </button>

              {profileOpen && (
                <div className="absolute right-0 mt-2 w-56 rounded-xl border border-[#232d3f] bg-[#131924] p-2 shadow-xl">
                  <div className="border-b border-[#232d3f] px-2.5 py-2 text-xs">
                    <div className="font-medium text-slate-100">{user?.full_name}</div>
                    <div className="truncate text-slate-400">{user?.email}</div>
                    <Badge variant="info" className="mt-1.5">
                      {user?.role}
                    </Badge>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setProfileOpen(false);
                      logout();
                    }}
                    className="mt-1 flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs text-rose-300 hover:bg-rose-500/10"
                  >
                    <LogOut className="h-3.5 w-3.5" />
                    Sign Out
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-6">{children}</main>
      </div>
    </div>
  );
}
