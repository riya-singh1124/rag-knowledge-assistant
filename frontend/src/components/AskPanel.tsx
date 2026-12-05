"use client";

import { useState } from "react";

import { api, ApiError } from "@/lib/api";
import type { AppConfig, DocumentItem, QueryResponse } from "@/lib/types";

import AnswerCard from "./AnswerCard";

interface Turn {
  id: number;
  question: string;
  response?: QueryResponse;
  error?: { message: string; code: string; requestId: string | null };
}

interface Props {
  config: AppConfig | null;
  documents: DocumentItem[];
  selected: Set<string>;
}

let nextTurnId = 1;

const PROVIDER_LABELS: Record<string, string> = {
  gemini: "Gemini",
  openai: "OpenAI",
  anthropic: "Claude",
  local: "Local (extractive, offline)",
};

// Matched to the pinned sample documents in backend/seed_data/.
const EXAMPLE_QUESTIONS = [
  "How does this assistant prevent hallucinated citations?",
  "How many days per week can employees work remotely?",
  "What service credit do I get if uptime drops to 98%?",
  "What is the capital of France?",
];

export default function AskPanel({ config, documents, selected }: Props) {
  const [question, setQuestion] = useState("");
  const [provider, setProvider] = useState<string>("");
  const [topK, setTopK] = useState<number | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);

  const maxChars = config?.max_question_chars ?? 2000;
  const effectiveTopK = topK ?? config?.default_top_k ?? 5;
  const effectiveProvider = provider || config?.default_llm_provider || "";
  const readyCount = documents.filter((d) => d.status === "ready").length;
  const trimmed = question.trim();
  const canAsk = !busy && trimmed.length >= 3 && trimmed.length <= maxChars && readyCount > 0;

  const ask = async (e?: React.FormEvent, override?: string) => {
    e?.preventDefault();
    const text = (override ?? question).trim();
    if (busy || text.length < 3 || text.length > maxChars || readyCount === 0) return;
    const turn: Turn = { id: nextTurnId++, question: text };
    setTurns((prev) => [turn, ...prev]);
    setQuestion("");
    setBusy(true);
    try {
      const response = await api.ask({
        question: text,
        top_k: effectiveTopK,
        provider: effectiveProvider || undefined,
        document_ids: selected.size ? [...selected] : undefined,
      });
      setTurns((prev) => prev.map((t) => (t.id === turn.id ? { ...t, response } : t)));
    } catch (err) {
      const error =
        err instanceof ApiError
          ? { message: err.message, code: err.code, requestId: err.requestId }
          : { message: "Unexpected error.", code: "unknown", requestId: null };
      setTurns((prev) => prev.map((t) => (t.id === turn.id ? { ...t, error } : t)));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel ask-panel" aria-labelledby="ask-heading">
      <div className="panel-head">
        <h2 id="ask-heading">Ask</h2>
        {config && !config.embedding_ready && (
          <span className="badge badge-warning">
            <span aria-hidden>!</span> Embedding provider “{config.embedding_provider}” has no API key
          </span>
        )}
      </div>

      <form className="ask-form" onSubmit={ask}>
        <textarea
          className="input"
          rows={3}
          value={question}
          maxLength={maxChars}
          placeholder={readyCount ? "Ask a question about your documents…" : "Index a document first"}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void ask();
          }}
        />
        <div className="ask-controls">
          <label className="control">
            Model
            <select
              className="input"
              value={effectiveProvider}
              onChange={(e) => setProvider(e.target.value)}
            >
              {(config?.llm_providers ?? []).map((p) => (
                <option key={p.name} value={p.name} disabled={!p.configured}>
                  {PROVIDER_LABELS[p.name] ?? p.name}
                  {p.configured ? "" : " — no key"}
                </option>
              ))}
            </select>
          </label>
          <label className="control">
            Top-k <strong>{effectiveTopK}</strong>
            <input
              type="range"
              min={1}
              max={config?.max_top_k ?? 20}
              value={effectiveTopK}
              onChange={(e) => setTopK(Number(e.target.value))}
            />
          </label>
          <span className="muted small">
            {trimmed.length}/{maxChars} · ⌘/Ctrl+Enter
          </span>
          <button className="btn btn-primary" type="submit" disabled={!canAsk}>
            {busy ? "Thinking…" : "Ask"}
          </button>
        </div>
      </form>

      <div className="turns">
        {turns.length === 0 && readyCount > 0 && (
          <div className="examples">
            <span className="muted small">Try:</span>
            {EXAMPLE_QUESTIONS.map((q) => (
              <button key={q} className="chip" onClick={() => void ask(undefined, q)} disabled={busy}>
                {q}
              </button>
            ))}
          </div>
        )}
        {turns.length === 0 && (
          <div className="empty">
            Answers are generated only from retrieved passages and cite them as [n]. If nothing relevant is
            found, the assistant says so instead of guessing.
          </div>
        )}
        {turns.map((t) => (
          <article key={t.id} className="turn">
            <p className="turn-question">{t.question}</p>
            {!t.response && !t.error && <p className="muted pulse">Retrieving and generating…</p>}
            {t.error && (
              <div className="note note-error">
                {t.error.message}
                {t.error.requestId && <span className="mono small"> · request {t.error.requestId}</span>}
              </div>
            )}
            {t.response && <AnswerCard response={t.response} />}
          </article>
        ))}
      </div>
    </section>
  );
}
