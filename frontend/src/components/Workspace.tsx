"use client";

import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { formatUsd } from "@/lib/format";
import type { AppConfig, DocumentItem } from "@/lib/types";

import AskPanel from "./AskPanel";
import DocumentPanel from "./DocumentPanel";

const WAKING_HINT_AFTER_MS = 2500;
const MAX_CONFIG_ATTEMPTS = 4;

export default function Workspace() {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [loadError, setLoadError] = useState<string | null>(null);
  const [waking, setWaking] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const page = await api.listDocuments();
      setDocuments(page.results);
      // Drop selections for documents that no longer exist or aren't ready.
      setSelected((prev) => {
        const ready = new Set(page.results.filter((d) => d.status === "ready").map((d) => d.id));
        return new Set([...prev].filter((id) => ready.has(id)));
      });
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "Could not load documents.");
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    // Free-tier hosting sleeps when idle; the first request can take ~1 min.
    const hint = setTimeout(() => !cancelled && setWaking(true), WAKING_HINT_AFTER_MS);

    (async () => {
      for (let attempt = 1; attempt <= MAX_CONFIG_ATTEMPTS && !cancelled; attempt++) {
        try {
          const cfg = await api.config();
          if (cancelled) return;
          setConfig(cfg);
          await refresh();
          break;
        } catch (err) {
          if (attempt === MAX_CONFIG_ATTEMPTS) {
            setLoadError(err instanceof ApiError ? err.message : "Could not reach the API server.");
          } else {
            await new Promise((r) => setTimeout(r, 3000));
          }
        }
      }
      clearTimeout(hint);
      if (!cancelled) setWaking(false);
    })();

    return () => {
      cancelled = true;
      clearTimeout(hint);
    };
  }, [refresh]);

  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const demo = config?.demo;

  return (
    <>
      {waking && (
        <div className="banner banner-info" role="status">
          <span className="spinner" aria-hidden /> Waking up the API server. This demo runs on free hosting that
          sleeps after 15 minutes of inactivity, so the first load can take up to a minute.
        </div>
      )}
      {demo?.demo_mode && (
        <div className="banner">
          <strong>Live demo.</strong> Sample documents are pre-loaded. Ask about them, or upload your own
          {demo.visitor_doc_ttl_hours ? ` (uploads are deleted after ${demo.visitor_doc_ttl_hours} h)` : ""}.
          Every answer cites its sources, and the Observability tab shows latency, tokens and cost for each query.
          {demo.budget_exhausted && (
            <span className="badge badge-warning" style={{ marginLeft: 8 }}>
              <span aria-hidden>!</span> Today&apos;s model budget
              {demo.daily_budget_usd ? ` (${formatUsd(demo.daily_budget_usd)})` : ""} is used up
            </span>
          )}
        </div>
      )}
      <div className="workspace">
        <DocumentPanel
          documents={documents}
          selected={selected}
          onToggle={toggle}
          onClearSelection={() => setSelected(new Set())}
          onChanged={refresh}
          maxUploadBytes={config?.max_upload_bytes ?? 4 * 1024 * 1024}
          uploadsEnabled={demo?.uploads_enabled ?? true}
          loadError={loadError}
        />
        <AskPanel config={config} documents={documents} selected={selected} />
      </div>
    </>
  );
}
