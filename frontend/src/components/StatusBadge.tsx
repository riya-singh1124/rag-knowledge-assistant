import type { DocumentStatus, QueryStatus } from "@/lib/types";

type Tone = "good" | "warning" | "serious" | "critical" | "neutral";

const QUERY: Record<QueryStatus, { tone: Tone; icon: string; label: string }> = {
  answered: { tone: "good", icon: "✓", label: "Grounded" },
  degraded: { tone: "serious", icon: "!", label: "Check citations" },
  insufficient: { tone: "warning", icon: "?", label: "Not in sources" },
  no_context: { tone: "warning", icon: "∅", label: "No relevant context" },
  error: { tone: "critical", icon: "×", label: "Error" },
};

const DOC: Record<DocumentStatus, { tone: Tone; icon: string; label: string }> = {
  ready: { tone: "good", icon: "✓", label: "Indexed" },
  processing: { tone: "neutral", icon: "…", label: "Processing" },
  failed: { tone: "critical", icon: "×", label: "Failed" },
};

/** Status is always icon + label, never colour alone. */
export function QueryStatusBadge({ status }: { status: QueryStatus }) {
  const s = QUERY[status];
  return (
    <span className={`badge badge-${s.tone}`}>
      <span aria-hidden>{s.icon}</span> {s.label}
    </span>
  );
}

export function DocStatusBadge({ status }: { status: DocumentStatus }) {
  const s = DOC[status];
  return (
    <span className={`badge badge-${s.tone}`}>
      <span aria-hidden>{s.icon}</span> {s.label}
    </span>
  );
}
