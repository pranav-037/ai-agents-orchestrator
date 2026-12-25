export function statusBadgeVariant(
  status?: string | null
): "success" | "warning" | "destructive" | "info" | "outline" | "default" {
  switch (status) {
    case "completed":
    case "approved":
    case "ok":
    case "ready":
      return "success";
    case "awaiting_approval":
    case "pending":
    case "running":
      return "warning";
    case "failed":
    case "rejected":
    case "invalidated":
    case "expired":
    case "unavailable":
    case "degraded":
      return "destructive";
    case "cancelled":
    case "disabled":
      return "outline";
    default:
      return "info";
  }
}

export function formatDurationMs(ms?: number | null): string {
  if (ms == null) return "—";
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(2)}s`;
}

export function formatDateTime(iso?: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
