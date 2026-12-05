"use client";

import { useRef, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { formatBytes, formatInt, formatMs, formatUsd, humanize } from "@/lib/format";
import type { DocumentItem } from "@/lib/types";

import { DocStatusBadge } from "./StatusBadge";

const ACCEPT = ".txt,.md,.markdown,.pdf";

interface Props {
  documents: DocumentItem[];
  selected: Set<string>;
  onToggle: (id: string) => void;
  onClearSelection: () => void;
  onChanged: () => Promise<void>;
  maxUploadBytes: number;
  uploadsEnabled: boolean;
  loadError: string | null;
}

export default function DocumentPanel({
  documents,
  selected,
  onToggle,
  onClearSelection,
  onChanged,
  maxUploadBytes,
  uploadsEnabled,
  loadError,
}: Props) {
  const [mode, setMode] = useState<"file" | "text">("file");
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const reset = () => {
    setTitle("");
    setText("");
    setFile(null);
    if (fileInput.current) fileInput.current.value = "";
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessage(null);
    // Client-side checks mirror the server's; the server remains the authority.
    if (mode === "file") {
      if (!file) return setMessage({ kind: "error", text: "Choose a file first." });
      if (file.size > maxUploadBytes)
        return setMessage({ kind: "error", text: `File exceeds ${formatBytes(maxUploadBytes)}.` });
    } else if (!title.trim() || !text.trim()) {
      return setMessage({ kind: "error", text: "Title and text are both required." });
    }

    setBusy(true);
    try {
      const doc =
        mode === "file"
          ? await api.uploadFile(file as File, title.trim() || undefined)
          : await api.createTextDocument(title.trim(), text);
      setMessage({
        kind: "ok",
        text: `Indexed “${doc.title}”: ${doc.chunk_count} chunks in ${formatMs(doc.ingest_latency_ms)}.`,
      });
      reset();
      await onChanged();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Upload failed.";
      setMessage({ kind: "error", text: msg });
      await onChanged();
    } finally {
      setBusy(false);
    }
  };

  const remove = async (doc: DocumentItem) => {
    if (!window.confirm(`Delete “${doc.title}” and its ${doc.chunk_count} chunks?`)) return;
    try {
      await api.deleteDocument(doc.id);
      await onChanged();
    } catch (err) {
      setMessage({ kind: "error", text: err instanceof ApiError ? err.message : "Delete failed." });
    }
  };

  return (
    <section className="panel docs-panel" aria-labelledby="docs-heading">
      <div className="panel-head">
        <h2 id="docs-heading">Knowledge base</h2>
        <span className="muted">{documents.length} documents</span>
      </div>

      {!uploadsEnabled && (
        <p className="note">Uploads are turned off in this demo. Ask questions about the sample documents.</p>
      )}
      {uploadsEnabled && (
      <form className="upload" onSubmit={submit}>
        <div className="segmented" role="tablist" aria-label="Source type">
          <button type="button" role="tab" aria-selected={mode === "file"} onClick={() => setMode("file")}>
            Upload file
          </button>
          <button type="button" role="tab" aria-selected={mode === "text"} onClick={() => setMode("text")}>
            Paste text
          </button>
        </div>

        <input
          className="input"
          placeholder={mode === "file" ? "Title (optional, defaults to file name)" : "Title"}
          value={title}
          maxLength={255}
          onChange={(e) => setTitle(e.target.value)}
        />

        {mode === "file" ? (
          <label className="dropzone">
            <input
              ref={fileInput}
              type="file"
              accept={ACCEPT}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
            <span>{file ? `${file.name} · ${formatBytes(file.size)}` : "Choose a .txt, .md or .pdf file"}</span>
          </label>
        ) : (
          <textarea
            className="input"
            rows={5}
            placeholder="Paste the document text…"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        )}

        <button className="btn btn-primary" type="submit" disabled={busy}>
          {busy ? "Indexing…" : "Index document"}
        </button>
        {message && (
          <p className={message.kind === "ok" ? "note note-ok" : "note note-error"} role="status">
            {message.text}
          </p>
        )}
      </form>
      )}

      {loadError && <p className="note note-error">{loadError}</p>}

      <div className="scope-row">
        <span className="muted">
          {selected.size === 0 ? "Searching all documents" : `Searching ${selected.size} selected`}
        </span>
        {selected.size > 0 && (
          <button className="link-btn" onClick={onClearSelection}>
            Clear
          </button>
        )}
      </div>

      <ul className="doc-list">
        {documents.map((doc) => (
          <li key={doc.id} className={selected.has(doc.id) ? "doc doc-selected" : "doc"}>
            <label className="doc-main">
              <input
                type="checkbox"
                checked={selected.has(doc.id)}
                disabled={doc.status !== "ready"}
                onChange={() => onToggle(doc.id)}
                aria-label={`Limit search to ${doc.title}`}
              />
              <span className="doc-title" title={doc.filename || doc.title}>
                {doc.title}
              </span>
            </label>
            <div className="doc-meta">
              <DocStatusBadge status={doc.status} />
              {doc.status === "ready" && (
                <span className="muted">
                  {formatInt(doc.chunk_count)} chunks · {formatInt(doc.token_count)} tok ·{" "}
                  {formatUsd(doc.embedding_cost_usd)}
                </span>
              )}
              {doc.status === "failed" && doc.error_code && (
                <span className="muted">{humanize(doc.error_code)}</span>
              )}
              {doc.pinned ? (
                <span className="tag">Sample</span>
              ) : (
                <button className="link-btn danger" onClick={() => remove(doc)} aria-label={`Delete ${doc.title}`}>
                  Delete
                </button>
              )}
            </div>
          </li>
        ))}
        {documents.length === 0 && !loadError && (
          <li className="empty">No documents yet. Upload one to start asking questions.</li>
        )}
      </ul>
    </section>
  );
}
