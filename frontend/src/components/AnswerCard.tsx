"use client";

import { Fragment, useState } from "react";

import { formatInt, formatMs, formatUsd, humanize } from "@/lib/format";
import type { QueryResponse, Source } from "@/lib/types";

import { QueryStatusBadge } from "./StatusBadge";

const CITATION = /\[(\d{1,3})\]/g;

/** Render answer text with [n] markers turned into buttons that reveal the source. */
function AnswerText({
  text,
  sources,
  onCite,
}: {
  text: string;
  sources: Source[];
  onCite: (n: number) => void;
}) {
  const parts: React.ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(CITATION)) {
    const n = Number(match[1]);
    const idx = match.index ?? 0;
    parts.push(text.slice(last, idx));
    const source = sources.find((s) => s.number === n);
    parts.push(
      source ? (
        <button
          key={`c${idx}`}
          className="cite"
          onClick={() => onCite(n)}
          title={`${source.document_title} · chunk ${source.chunk_ordinal}`}
        >
          {n}
        </button>
      ) : (
        <Fragment key={`c${idx}`}>{match[0]}</Fragment>
      ),
    );
    last = idx + match[0].length;
  }
  parts.push(text.slice(last));
  return <p className="answer-text">{parts}</p>;
}

export default function AnswerCard({ response }: { response: QueryResponse }) {
  const [open, setOpen] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);
  const { usage, latency_ms: lat } = response;

  const visible = showAll ? response.sources : response.sources.filter((s) => s.cited);
  const reveal = (n: number) => {
    setShowAll(true);
    setOpen(n);
    requestAnimationFrame(() =>
      document.getElementById(`src-${response.request_id}-${n}`)?.scrollIntoView({ block: "nearest" }),
    );
  };

  return (
    <div className="answer">
      <div className="answer-head">
        <QueryStatusBadge status={response.status} />
        {response.failure_mode && response.status !== "answered" && (
          <span className="muted small">{humanize(response.failure_mode)}</span>
        )}
      </div>

      <AnswerText text={response.answer} sources={response.sources} onCite={reveal} />

      {response.sources.length > 0 && (
        <div className="sources">
          <div className="sources-head">
            <span>
              Sources · {response.sources.filter((s) => s.cited).length} cited of {response.sources.length}{" "}
              retrieved
            </span>
            <button className="link-btn" onClick={() => setShowAll((v) => !v)}>
              {showAll ? "Show cited only" : "Show all retrieved"}
            </button>
          </div>
          <ol className="source-list">
            {visible.map((s) => (
              <li key={s.number} id={`src-${response.request_id}-${s.number}`} className="source">
                <button className="source-row" onClick={() => setOpen(open === s.number ? null : s.number)}>
                  <span className="source-num">{s.number}</span>
                  <span className="source-title">{s.document_title}</span>
                  <span className="muted small">chunk {s.chunk_ordinal}</span>
                  <span className="score" title={`cosine similarity ${s.score}`}>
                    <span className="score-track">
                      <span className="score-fill" style={{ width: `${Math.max(0, Math.min(1, s.score)) * 100}%` }} />
                    </span>
                    <span className="mono small">{s.score.toFixed(3)}</span>
                  </span>
                </button>
                {open === s.number && <blockquote className="source-text">{s.content}</blockquote>}
              </li>
            ))}
          </ol>
        </div>
      )}

      <dl className="telemetry">
        <div>
          <dt>Latency</dt>
          <dd>
            {formatMs(lat.total)}{" "}
            <span className="muted">
              (embed {formatMs(lat.embed)} · search {formatMs(lat.retrieve)} · LLM {formatMs(lat.generate)})
            </span>
          </dd>
        </div>
        <div>
          <dt>Tokens</dt>
          <dd>
            {formatInt(usage.prompt_tokens)} in · {formatInt(usage.completion_tokens)} out ·{" "}
            {formatInt(usage.embedding_tokens)} embed
          </dd>
        </div>
        <div>
          <dt>Cost</dt>
          <dd>
            {formatUsd(usage.cost_usd)}
            {!usage.cost_known && <span className="muted"> (price unknown for model)</span>}
          </dd>
        </div>
        <div>
          <dt>Model</dt>
          <dd className="mono small">{usage.chat_model || usage.provider}</dd>
        </div>
        <div>
          <dt>Request</dt>
          <dd className="mono small">{response.request_id}</dd>
        </div>
      </dl>
    </div>
  );
}
