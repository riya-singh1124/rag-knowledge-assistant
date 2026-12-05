"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { formatInt, formatMs, formatPct, formatTime, formatUsd, humanize } from "@/lib/format";
import type { Metrics, QueryLogItem } from "@/lib/types";

import { QueryStatusBadge } from "./StatusBadge";

const WINDOWS = [
  { hours: 1, label: "1h" },
  { hours: 24, label: "24h" },
  { hours: 168, label: "7d" },
  { hours: 720, label: "30d" },
];

/* ---------------------------------------------------------------- tiles */

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {sub && <div className="tile-sub">{sub}</div>}
    </div>
  );
}

/* ------------------------------------------------- stage latency (stacked) */

const STAGES = [
  { key: "embed", label: "Embed query", color: "var(--series-1)" },
  { key: "retrieve", label: "Vector search", color: "var(--series-2)" },
  { key: "generate", label: "LLM generation", color: "var(--series-3)" },
] as const;

function StageBar({ stages }: { stages: Metrics["latency_ms"]["stages_avg"] }) {
  const [hover, setHover] = useState<string | null>(null);
  const values = STAGES.map((s) => ({ ...s, ms: stages[s.key] ?? 0 }));
  const total = values.reduce((sum, v) => sum + v.ms, 0);
  if (total <= 0) return <p className="muted">No completed queries in this window.</p>;

  return (
    <div className="stagebar">
      <div className="stagebar-track" role="img" aria-label="Average latency by pipeline stage">
        {values.map((v) =>
          v.ms > 0 ? (
            <div
              key={v.key}
              className={hover && hover !== v.key ? "stage-seg dim" : "stage-seg"}
              style={{ flexGrow: v.ms, background: v.color }}
              onMouseEnter={() => setHover(v.key)}
              onMouseLeave={() => setHover(null)}
            />
          ) : null,
        )}
      </div>
      <ul className="legend">
        {values.map((v) => (
          <li
            key={v.key}
            className={hover === v.key ? "legend-item active" : "legend-item"}
            onMouseEnter={() => setHover(v.key)}
            onMouseLeave={() => setHover(null)}
          >
            <span className="swatch" style={{ background: v.color }} />
            {v.label}
            <strong>{formatMs(v.ms)}</strong>
            <span className="muted">{((v.ms / total) * 100).toFixed(0)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/* --------------------------------------------------- volume over time */

interface Bucket {
  start: Date;
  queries: number;
  errors: number;
  latencySum: number;
  latencyN: number;
  cost: number;
}

function buildBuckets(metrics: Metrics): { buckets: Bucket[]; bucketHours: number } {
  const bucketHours = metrics.window_hours > 168 ? 24 : 1;
  const stepMs = bucketHours * 3_600_000;
  const now = Date.now();
  const end = Math.floor(now / stepMs) * stepMs;
  const start = end - Math.ceil(metrics.window_hours / bucketHours - 1) * stepMs;
  const buckets: Bucket[] = [];
  for (let t = start; t <= end; t += stepMs) {
    buckets.push({ start: new Date(t), queries: 0, errors: 0, latencySum: 0, latencyN: 0, cost: 0 });
  }
  for (const row of metrics.timeseries) {
    const t = Math.floor(new Date(row.bucket).getTime() / stepMs) * stepMs;
    const b = buckets[Math.round((t - start) / stepMs)];
    if (!b) continue;
    b.queries += row.queries;
    b.errors += row.errors;
    b.cost += Number(row.cost_usd);
    if (row.avg_latency_ms !== null) {
      b.latencySum += row.avg_latency_ms * row.queries;
      b.latencyN += row.queries;
    }
  }
  return { buckets, bucketHours };
}

function VolumeChart({ metrics }: { metrics: Metrics }) {
  const { buckets, bucketHours } = useMemo(() => buildBuckets(metrics), [metrics]);
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...buckets.map((b) => b.queries));
  const niceMax = max <= 4 ? max : Math.ceil(max / 4) * 4;
  const ticks = [niceMax, niceMax / 2, 0];
  const label = (d: Date) =>
    bucketHours === 24
      ? d.toLocaleDateString(undefined, { month: "short", day: "numeric" })
      : d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const hovered = hover !== null ? buckets[hover] : undefined;

  return (
    <div className="volume">
      <ul className="legend">
        <li className="legend-item">
          <span className="swatch" style={{ background: "var(--series-1)" }} /> Completed
        </li>
        <li className="legend-item">
          <span className="swatch" style={{ background: "var(--status-critical)" }} />
          <span aria-hidden>×</span> Errors
        </li>
      </ul>
      <div className="vchart">
        <div className="vchart-axis">
          {ticks.map((t) => (
            <span key={t}>{Number.isInteger(t) ? t : t.toFixed(1)}</span>
          ))}
        </div>
        <div className="vchart-plot" onMouseLeave={() => setHover(null)}>
          <div className="vchart-grid">
            {ticks.map((t) => (
              <span key={t} />
            ))}
          </div>
          <div className="vchart-bars">
            {buckets.map((b, i) => {
              const ok = b.queries - b.errors;
              return (
                <div
                  key={b.start.toISOString()}
                  className={hover === i ? "vbar-col active" : "vbar-col"}
                  onMouseEnter={() => setHover(i)}
                >
                  <div className="vbar-stack" style={{ height: `${(b.queries / niceMax) * 100}%` }}>
                    {b.errors > 0 && <div className="vbar-seg err" style={{ flexGrow: b.errors }} />}
                    {ok > 0 && <div className="vbar-seg ok" style={{ flexGrow: ok }} />}
                  </div>
                </div>
              );
            })}
          </div>
          {hovered && (
            <div
              className="tooltip"
              style={{ left: `${((hover! + 0.5) / buckets.length) * 100}%` }}
              role="status"
            >
              <strong>{hovered.start.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</strong>
              <span>{formatInt(hovered.queries)} queries · {formatInt(hovered.errors)} errors</span>
              <span>
                avg {formatMs(hovered.latencyN ? hovered.latencySum / hovered.latencyN : null)} ·{" "}
                {formatUsd(hovered.cost)}
              </span>
            </div>
          )}
        </div>
      </div>
      <div className="vchart-x">
        <span>{buckets[0] && label(buckets[0].start)}</span>
        <span>{buckets.at(-1) && label(buckets.at(-1)!.start)}</span>
      </div>
      <details className="table-view">
        <summary>View as table</summary>
        <table className="table">
          <thead>
            <tr>
              <th>{bucketHours === 24 ? "Day" : "Hour"}</th>
              <th>Queries</th>
              <th>Errors</th>
              <th>Avg latency</th>
              <th>Cost</th>
            </tr>
          </thead>
          <tbody>
            {buckets
              .filter((b) => b.queries > 0)
              .map((b) => (
                <tr key={b.start.toISOString()}>
                  <td>{b.start.toLocaleString()}</td>
                  <td>{b.queries}</td>
                  <td>{b.errors}</td>
                  <td>{formatMs(b.latencyN ? b.latencySum / b.latencyN : null)}</td>
                  <td>{formatUsd(b.cost)}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}

/* ----------------------------------------------------------- dashboard */

export default function MetricsDashboard() {
  const [hours, setHours] = useState(24);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [logs, setLogs] = useState<QueryLogItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [m, l] = await Promise.all([api.metrics(hours), api.queryLogs(25)]);
      setMetrics(m);
      setLogs(l.results);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load metrics.");
    } finally {
      setLoading(false);
    }
  }, [hours]);

  useEffect(() => {
    void load();
    const timer = setInterval(load, 30_000);
    return () => clearInterval(timer);
  }, [load]);

  const maxFailure = Math.max(1, ...(metrics?.queries.by_failure_mode.map((f) => f.count) ?? [1]));

  return (
    <div className="dashboard viz-root">
      <div className="filters">
        <h1>Observability</h1>
        <div className="segmented" role="tablist" aria-label="Time window">
          {WINDOWS.map((w) => (
            <button key={w.hours} role="tab" aria-selected={hours === w.hours} onClick={() => setHours(w.hours)}>
              {w.label}
            </button>
          ))}
        </div>
        <button className="btn" onClick={() => void load()} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      </div>

      {error && <p className="note note-error">{error}</p>}

      {metrics && (
        <>
          <section className="tiles">
            <Tile label="Queries" value={formatInt(metrics.queries.total)} sub={`${formatInt(metrics.queries.errors)} errors`} />
            <Tile label="Grounded answers" value={formatPct(metrics.queries.grounded_rate)} sub="valid citations, in-source" />
            <Tile label="Error rate" value={formatPct(metrics.queries.error_rate)} />
            <Tile label="Latency p50 / p95" value={`${formatMs(metrics.latency_ms.p50)} / ${formatMs(metrics.latency_ms.p95)}`} sub={`p99 ${formatMs(metrics.latency_ms.p99)}`} />
            <Tile label="Spend" value={formatUsd(metrics.cost_usd.total)} sub={`${formatUsd(metrics.cost_usd.avg_per_query)} / query`} />
            <Tile label="Tokens" value={formatInt(metrics.tokens.prompt + metrics.tokens.completion)} sub={`${formatInt(metrics.tokens.prompt)} in · ${formatInt(metrics.tokens.completion)} out`} />
            <Tile label="Corpus" value={`${formatInt(metrics.corpus.ready)} docs`} sub={`${formatInt(metrics.corpus.chunks)} chunks · ${formatUsd(metrics.corpus.ingest_cost_usd)} to embed`} />
            <Tile label="Avg top similarity" value={metrics.queries.avg_top_score?.toFixed(3) ?? "–"} />
          </section>

          {metrics.cost_usd.queries_with_unknown_price > 0 && (
            <p className="note note-warn">
              <span aria-hidden>!</span> {metrics.cost_usd.queries_with_unknown_price} queries used a model with no price
              configured; set MODEL_PRICING_JSON to include them in spend.
            </p>
          )}

          <section className="card">
            <h2>Where the time goes</h2>
            <p className="muted small">Average per query, by pipeline stage</p>
            <StageBar stages={metrics.latency_ms.stages_avg} />
          </section>

          <section className="card">
            <h2>Query volume</h2>
            <p className="muted small">Per {metrics.window_hours > 168 ? "day" : "hour"}, last {WINDOWS.find((w) => w.hours === hours)?.label}</p>
            <VolumeChart metrics={metrics} />
          </section>

          <div className="two-col">
            <section className="card">
              <h2>Failure modes</h2>
              {metrics.queries.by_failure_mode.length === 0 ? (
                <p className="muted">No failures recorded.</p>
              ) : (
                <table className="table">
                  <tbody>
                    {metrics.queries.by_failure_mode.map((f) => (
                      <tr key={f.failure_mode}>
                        <td>{humanize(f.failure_mode)}</td>
                        <td className="bar-cell">
                          <span className="hbar" style={{ width: `${(f.count / maxFailure) * 100}%` }} />
                        </td>
                        <td className="num">{f.count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>

            <section className="card">
              <h2>By model</h2>
              <table className="table">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th className="num">Queries</th>
                    <th className="num">Avg latency</th>
                    <th className="num">Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {metrics.by_model.map((m) => (
                    <tr key={`${m.provider}/${m.chat_model}`}>
                      <td>
                        <span className="mono small">{m.chat_model || m.provider}</span>
                        {m.errors > 0 && <span className="muted small"> · {m.errors} err</span>}
                      </td>
                      <td className="num">{m.queries}</td>
                      <td className="num">{formatMs(m.avg_latency_ms)}</td>
                      <td className="num">{formatUsd(m.cost_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          </div>
        </>
      )}

      <section className="card">
        <h2>Recent queries</h2>
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>Time</th>
                <th>Outcome</th>
                <th>Model</th>
                <th className="num">Latency</th>
                <th className="num">Tokens in/out</th>
                <th className="num">Cost</th>
                <th>Request</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((l) => (
                <tr key={l.id}>
                  <td>{formatTime(l.created_at)}</td>
                  <td>
                    <QueryStatusBadge status={l.status} />
                    {l.failure_mode && <div className="muted small">{humanize(l.failure_mode)}</div>}
                  </td>
                  <td className="mono small">{l.chat_model || l.llm_provider}</td>
                  <td className="num">{formatMs(l.latency_ms)}</td>
                  <td className="num">
                    {formatInt(l.prompt_tokens)} / {formatInt(l.completion_tokens)}
                  </td>
                  <td className="num">{formatUsd(l.cost_usd)}</td>
                  <td className="mono small">{l.request_id.slice(0, 12)}</td>
                </tr>
              ))}
              {logs.length === 0 && (
                <tr>
                  <td colSpan={7} className="muted">
                    No queries yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
