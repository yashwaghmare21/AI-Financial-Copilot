/**
 * components/upload/BankStatementUploader.tsx
 *
 * Three-stage upload flow:
 *   Stage 1 — DROP ZONE      drag-and-drop or click-to-select
 *   Stage 2 — PREVIEW        parsed rows before committing, bank detection
 *   Stage 3 — RESULT         import summary with stats and error list
 *
 * Props
 * ─────
 *   onSuccess     called with UploadResult after a successful import
 *   onClose       optional close / dismiss handler
 *   compact       render a smaller inline version (no preview step)
 *   className     additional tailwind classes on the root element
 *
 * Backend endpoints used
 * ──────────────────────
 *   POST /api/transactions/upload          → UploadResult  (commits to DB)
 *   POST /api/transactions/upload/preview  → preview rows  (read-only)
 *   GET  /api/transactions/upload/formats  → supported bank list
 */

"use client";

import React, {
  useCallback, useEffect, useRef, useState,
} from "react";
import { useDropzone } from "react-dropzone";
import { transactionApi } from "@/lib/api";
import { fmtCurrency, fmtDate, cn } from "@/lib/utils";
import type { UploadResult } from "@/types";

// ─────────────────────────────────────────────────────────────────────────────
// Sub-types
// ─────────────────────────────────────────────────────────────────────────────

type Stage = "drop" | "previewing" | "uploading" | "done" | "error";

interface PreviewRow {
  row_number: number;
  date: string;
  description: string;
  merchant: string | null;
  amount: number;
  transaction_type: "debit" | "credit";
  category: string;
  confidence: number;
}

interface SupportedBank {
  key: string;
  bank_name: string;
  required_cols: string[];
  currency: string;
}

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 ** 2).toFixed(2)} MB`;
}

function plural(n: number, word: string) {
  return `${n.toLocaleString()} ${word}${n !== 1 ? "s" : ""}`;
}

const CATEGORY_COLOURS: Record<string, string> = {
  Food: "#f97316", Shopping: "#3b82f6", Travel: "#8b5cf6",
  Bills: "#ef4444", Entertainment: "#ec4899", Subscriptions: "#06b6d4",
  Health: "#22c55e", Education: "#eab308", Transfers: "#94a3b8", Other: "#64748b",
};

function catDot(cat: string) {
  return (
    <span
      className="inline-block w-2 h-2 rounded-sm shrink-0"
      style={{ background: CATEGORY_COLOURS[cat] ?? "#64748b" }}
    />
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Props
// ─────────────────────────────────────────────────────────────────────────────

interface BankStatementUploaderProps {
  onSuccess?: (result: UploadResult) => void;
  onClose?: () => void;
  compact?: boolean;
  className?: string;
}

// ─────────────────────────────────────────────────────────────────────────────
// Component
// ─────────────────────────────────────────────────────────────────────────────

export default function BankStatementUploader({
  onSuccess,
  onClose,
  compact = false,
  className,
}: BankStatementUploaderProps) {
  const [stage,         setStage]         = useState<Stage>("drop");
  const [file,          setFile]          = useState<File | null>(null);
  const [preview,       setPreview]       = useState<PreviewRow[]>([]);
  const [previewMeta,   setPreviewMeta]   = useState<any>(null);
  const [result,        setResult]        = useState<UploadResult | null>(null);
  const [error,         setError]         = useState<string>("");
  const [progress,      setProgress]      = useState(0);
  const [banks,         setBanks]         = useState<SupportedBank[]>([]);
  const [showErrors,    setShowErrors]    = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  // Fetch supported formats on mount for the hint section
  useEffect(() => {
    transactionApi.formats()
      .then((d: any) => setBanks(d?.formats ?? d ?? []))
      .catch(() => {});
  }, []);

  // ── Dropzone ──────────────────────────────────────────────────────────────

  const onDrop = useCallback(async (accepted: File[], rejected: File[]) => {
    if (rejected.length) {
      setError(
        rejected[0]?.errors?.[0]?.message ?? "Only CSV files are accepted (max 10 MB)."
      );
      setStage("error");
      return;
    }
    if (!accepted[0]) return;

    const f = accepted[0];
    setFile(f);
    setError("");

    if (compact) {
      // Skip preview in compact mode — go straight to upload
      await runUpload(f);
    } else {
      await runPreview(f);
    }
  }, [compact]); // eslint-disable-line

  const { getRootProps, getInputProps, isDragActive, isDragReject } = useDropzone({
    onDrop,
    accept: {
      "text/csv": [".csv"],
      "application/vnd.ms-excel": [".csv"],
      "text/plain": [".csv"],
    },
    maxFiles: 1,
    maxSize: 10 * 1024 * 1024,
    disabled: stage !== "drop",
  });

  // ── Preview ───────────────────────────────────────────────────────────────

  async function runPreview(f: File) {
    setStage("previewing");
    try {
      const data = await transactionApi.preview(f) as any;
      setPreview(data?.preview ?? []);
      setPreviewMeta(data?.summary ?? null);
    } catch (err: any) {
      const msg = err?.response?.data?.detail?.errors?.[0]
        ?? err?.response?.data?.detail?.message
        ?? err?.response?.data?.detail
        ?? "Preview failed — check the file format.";
      setError(typeof msg === "string" ? msg : JSON.stringify(msg));
      setStage("error");
    }
  }

  // ── Upload ────────────────────────────────────────────────────────────────

  async function runUpload(f?: File) {
    const target = f ?? file;
    if (!target) return;

    abortRef.current = new AbortController();
    setStage("uploading");
    setProgress(0);

    // Simulate progress ticks while the real upload happens
    const ticker = setInterval(() => {
      setProgress(p => Math.min(p + Math.random() * 8, 88));
    }, 350);

    try {
      const data = await transactionApi.upload(target) as UploadResult;
      clearInterval(ticker);
      setProgress(100);
      setResult(data);
      setStage("done");
      onSuccess?.(data);
    } catch (err: any) {
      clearInterval(ticker);
      const raw = err?.response?.data?.detail;
      const msg = typeof raw === "object"
        ? raw?.message ?? raw?.errors?.[0] ?? JSON.stringify(raw)
        : raw ?? "Upload failed. Please try again.";
      setError(msg);
      setStage("error");
    }
  }

  // ── Reset ─────────────────────────────────────────────────────────────────

  function reset() {
    abortRef.current?.abort();
    setStage("drop");
    setFile(null);
    setPreview([]);
    setPreviewMeta(null);
    setResult(null);
    setError("");
    setProgress(0);
    setShowErrors(false);
  }

  // ─────────────────────────────────────────────────────────────────────────
  // Render helpers
  // ─────────────────────────────────────────────────────────────────────────

  const rootCls = cn(
    "w-full font-sans",
    compact && "max-w-lg",
    className,
  );

  // ── Stage: Drop ──────────────────────────────────────────────────────────

  if (stage === "drop") {
    return (
      <div className={rootCls}>
        {/* Drop zone */}
        <div
          {...getRootProps()}
          className={cn(
            "relative overflow-hidden border-2 border-dashed rounded-2xl",
            "cursor-pointer transition-all duration-200 select-none",
            compact ? "p-6" : "p-10",
            isDragActive && !isDragReject
              ? "border-brand-500 bg-brand-500/5 scale-[1.005]"
              : isDragReject
              ? "border-red-500 bg-red-500/5"
              : "border-surface-border hover:border-surface-muted hover:bg-surface-hover/40",
          )}
        >
          <input {...getInputProps()} />

          {/* Background grid pattern */}
          {!compact && (
            <div
              className="absolute inset-0 opacity-[0.03] pointer-events-none"
              style={{
                backgroundImage:
                  "radial-gradient(circle, #22c55e 1px, transparent 1px)",
                backgroundSize: "28px 28px",
              }}
            />
          )}

          <div className="relative flex flex-col items-center gap-4 text-center">
            {/* Icon */}
            <div
              className={cn(
                "flex items-center justify-center rounded-2xl transition-all duration-300",
                compact ? "w-12 h-12" : "w-16 h-16",
                isDragActive && !isDragReject
                  ? "bg-brand-500/20 rotate-3"
                  : isDragReject
                  ? "bg-red-500/15"
                  : "bg-surface-hover",
              )}
            >
              {isDragReject ? (
                <svg className="w-6 h-6 text-red-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M6 18L18 6M6 6l12 12" />
                </svg>
              ) : (
                <svg
                  className={cn(
                    "transition-colors",
                    compact ? "w-6 h-6" : "w-7 h-7",
                    isDragActive ? "text-brand-400" : "text-slate-500",
                  )}
                  fill="none" viewBox="0 0 24 24" stroke="currentColor"
                >
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                    d="M9 13h6m-3-3v6m5 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
              )}
            </div>

            {/* Copy */}
            <div>
              <p className={cn(
                "font-semibold",
                compact ? "text-sm" : "text-base",
                isDragActive && !isDragReject ? "text-brand-400" : "text-slate-200",
              )}>
                {isDragReject
                  ? "Only CSV files are accepted"
                  : isDragActive
                  ? "Drop to import"
                  : "Upload bank statement"}
              </p>
              {!compact && (
                <p className="text-sm text-slate-500 mt-1.5 max-w-xs leading-relaxed">
                  Drag & drop your CSV, or{" "}
                  <span className="text-brand-400 hover:text-brand-300 transition-colors">
                    click to browse
                  </span>
                </p>
              )}
              {!compact && (
                <p className="text-xs text-slate-600 mt-1">
                  .csv &nbsp;·&nbsp; max 10 MB &nbsp;·&nbsp; auto bank detection
                </p>
              )}
            </div>

            {/* Supported banks pill row */}
            {!compact && banks.length > 0 && (
              <div className="flex flex-wrap justify-center gap-1.5 max-w-sm">
                {banks.slice(0, 8).map((b) => (
                  <span
                    key={b.key}
                    className="px-2 py-0.5 bg-surface-hover border border-surface-border rounded-full text-2xs text-slate-500 font-medium"
                  >
                    {b.bank_name}
                  </span>
                ))}
                {banks.length > 8 && (
                  <span className="px-2 py-0.5 bg-surface-hover border border-surface-border rounded-full text-2xs text-slate-500">
                    +{banks.length - 8} more
                  </span>
                )}
              </div>
            )}
          </div>
        </div>

        {onClose && (
          <button
            onClick={onClose}
            className="btn-ghost btn-sm w-full mt-3 text-slate-500"
          >
            Cancel
          </button>
        )}
      </div>
    );
  }

  // ── Stage: Previewing ────────────────────────────────────────────────────

  if (stage === "previewing") {
    return (
      <div className={rootCls}>
        {/* Header */}
        <div className="flex items-start justify-between mb-4">
          <div>
            <p className="text-sm font-semibold text-slate-200">
              Preview Import
            </p>
            <p className="text-xs text-slate-500 mt-0.5">
              {file?.name}
              {previewMeta?.bank_detected && (
                <> &nbsp;·&nbsp;
                  <span className="text-brand-400">{previewMeta.bank_detected}</span>
                </>
              )}
              {previewMeta?.total_rows != null && (
                <> &nbsp;·&nbsp; {plural(previewMeta.total_rows, "row")}</>
              )}
            </p>
          </div>
          <button onClick={reset} className="btn-ghost btn-icon">
            <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        {/* Preview table */}
        {preview.length > 0 ? (
          <div className="border border-surface-border rounded-xl overflow-hidden mb-4">
            <div className="overflow-x-auto max-h-64">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-surface-border bg-surface-elevated sticky top-0">
                    {["Date", "Description", "Amount", "Category", "Conf."].map(h => (
                      <th
                        key={h}
                        className={cn(
                          "py-2 px-3 text-left text-2xs font-semibold text-slate-500 uppercase tracking-wide whitespace-nowrap",
                          h === "Amount" && "text-right",
                          h === "Conf."  && "text-right hidden md:table-cell",
                        )}
                      >
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.map((row) => (
                    <tr
                      key={row.row_number}
                      className="border-b border-surface-border/50 last:border-0 hover:bg-surface-hover/40 transition-colors"
                    >
                      <td className="py-2 px-3 text-slate-400 whitespace-nowrap">
                        {fmtDate(row.date, "dd MMM")}
                      </td>
                      <td className="py-2 px-3 text-slate-300 max-w-[200px]">
                        <div className="truncate">{row.description}</div>
                        {row.merchant && (
                          <div className="text-slate-500 truncate">{row.merchant}</div>
                        )}
                      </td>
                      <td className={cn(
                        "py-2 px-3 text-right font-medium tabular-nums whitespace-nowrap",
                        row.transaction_type === "debit" ? "text-red-400" : "text-brand-400",
                      )}>
                        {row.transaction_type === "debit" ? "−" : "+"}
                        {fmtCurrency(row.amount, "INR")}
                      </td>
                      <td className="py-2 px-3">
                        <div className="flex items-center gap-1.5">
                          {catDot(row.category)}
                          <span className="text-slate-400">{row.category}</span>
                        </div>
                      </td>
                      <td className="py-2 px-3 text-right text-slate-500 hidden md:table-cell tabular-nums">
                        {(row.confidence * 100).toFixed(0)}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {previewMeta?.total_rows > preview.length && (
              <div className="px-3 py-2 bg-surface-elevated border-t border-surface-border">
                <p className="text-2xs text-slate-500">
                  Showing {preview.length} of {plural(previewMeta.total_rows, "row")} — all will be imported
                </p>
              </div>
            )}
          </div>
        ) : (
          <div className="card p-6 text-center mb-4">
            <p className="text-sm text-slate-400">Loading preview…</p>
          </div>
        )}

        {/* Action buttons */}
        <div className="flex gap-2">
          <button onClick={reset} className="btn-secondary btn-sm flex-1">
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" />
            </svg>
            Back
          </button>
          <button
            onClick={() => runUpload()}
            className="btn-primary btn-sm flex-[2]"
            disabled={preview.length === 0}
          >
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
            </svg>
            Import {previewMeta?.total_rows ? plural(previewMeta.total_rows, "transaction") : "all transactions"}
          </button>
        </div>
      </div>
    );
  }

  // ── Stage: Uploading ─────────────────────────────────────────────────────

  if (stage === "uploading") {
    return (
      <div className={rootCls}>
        <div className="card p-6">
          {/* File info */}
          <div className="flex items-center gap-3 mb-5">
            <div className="w-9 h-9 rounded-xl bg-brand-500/15 border border-brand-500/20 flex items-center justify-center shrink-0">
              <svg className="w-4 h-4 text-brand-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                  d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
              </svg>
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-slate-200 truncate">{file?.name}</p>
              <p className="text-xs text-slate-500">{fmtBytes(file?.size ?? 0)}</p>
            </div>
          </div>

          {/* Progress bar */}
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="text-slate-400 animate-pulse">
                {progress < 30 ? "Detecting bank format…"
                  : progress < 55 ? "Parsing transactions…"
                  : progress < 75 ? "Classifying categories…"
                  : progress < 90 ? "Checking for duplicates…"
                  : "Saving to database…"}
              </span>
              <span className="text-slate-500 tabular-nums">{Math.round(progress)}%</span>
            </div>

            <div className="h-1.5 bg-surface-hover rounded-full overflow-hidden">
              <div
                className="h-full bg-brand-500 rounded-full transition-all duration-500 ease-out"
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>

          {/* Processing steps */}
          <div className="mt-4 space-y-1.5">
            {[
              { label: "Format detection",    done: progress >= 25 },
              { label: "Parsing rows",         done: progress >= 50 },
              { label: "AI classification",    done: progress >= 70 },
              { label: "Deduplication check",  done: progress >= 85 },
            ].map(step => (
              <div key={step.label} className="flex items-center gap-2.5">
                <div className={cn(
                  "w-4 h-4 rounded-full flex items-center justify-center transition-all duration-300",
                  step.done
                    ? "bg-brand-500/20 border border-brand-500/30"
                    : "bg-surface-hover border border-surface-border",
                )}>
                  {step.done && (
                    <svg className="w-2.5 h-2.5 text-brand-400" fill="none" viewBox="0 0 10 10">
                      <path d="M2 5l2.5 2.5L8 2.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/>
                    </svg>
                  )}
                </div>
                <span className={cn(
                  "text-xs transition-colors",
                  step.done ? "text-slate-300" : "text-slate-600",
                )}>
                  {step.label}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  // ── Stage: Done ──────────────────────────────────────────────────────────

  if (stage === "done" && result) {
    const hasErrors = result.parse_errors?.length > 0;
    return (
      <div className={rootCls}>
        <div className="card p-5">
          {/* Success header */}
          <div className="flex items-start justify-between mb-4">
            <div className="flex items-center gap-3">
              <div className="w-9 h-9 rounded-xl bg-brand-500/15 border border-brand-500/20 flex items-center justify-center shrink-0">
                <svg className="w-4 h-4 text-brand-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                </svg>
              </div>
              <div>
                <p className="text-sm font-semibold text-slate-100">Import complete</p>
                <p className="text-xs text-slate-500 mt-0.5">
                  {result.bank_detected}
                  {result.processing_ms && (
                    <> &nbsp;·&nbsp; {result.processing_ms}ms</>
                  )}
                </p>
              </div>
            </div>
            <button onClick={reset} className="btn-ghost btn-icon" title="Upload another">
              <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                  d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
            </button>
          </div>

          {/* Stat grid */}
          <div className="grid grid-cols-3 gap-2 mb-4">
            {[
              { label: "Imported",   value: result.inserted,       colour: "text-brand-400",  bg: "bg-brand-500/10",   border: "border-brand-500/20" },
              { label: "Duplicates", value: result.duplicates_db,  colour: "text-slate-400",  bg: "bg-surface-hover",  border: "border-surface-border" },
              { label: "Skipped",    value: result.skipped,        colour: result.skipped > 0 ? "text-orange-400" : "text-slate-400", bg: "bg-surface-hover", border: "border-surface-border" },
            ].map(s => (
              <div key={s.label} className={cn("rounded-lg p-3 text-center border", s.bg, s.border)}>
                <p className={cn("text-xl font-bold tabular-nums", s.colour)}>{s.value.toLocaleString()}</p>
                <p className="text-2xs text-slate-500 mt-0.5 font-medium">{s.label}</p>
              </div>
            ))}
          </div>

          {/* Financial summary */}
          {(result.total_debit > 0 || result.total_income > 0) && (
            <div className="flex gap-3 mb-4">
              <div className="flex-1 px-3 py-2 rounded-lg bg-red-500/5 border border-red-500/15">
                <p className="text-2xs text-slate-500 font-medium uppercase tracking-wide">Total Debits</p>
                <p className="text-sm font-semibold text-red-400 mt-0.5 tabular-nums">
                  {fmtCurrency(result.total_debit, result.currency, true)}
                </p>
              </div>
              <div className="flex-1 px-3 py-2 rounded-lg bg-brand-500/5 border border-brand-500/15">
                <p className="text-2xs text-slate-500 font-medium uppercase tracking-wide">Total Credits</p>
                <p className="text-sm font-semibold text-brand-400 mt-0.5 tabular-nums">
                  {fmtCurrency(result.total_credit, result.currency, true)}
                </p>
              </div>
            </div>
          )}

          {/* Detail pills */}
          <div className="flex flex-wrap gap-1.5 mb-3 text-2xs">
            {result.date_range && (
              <span className="px-2 py-1 bg-surface-hover border border-surface-border rounded-full text-slate-500">
                {fmtDate(result.date_range[0], "dd MMM")} – {fmtDate(result.date_range[1], "dd MMM yyyy")}
              </span>
            )}
            {result.auto_classified > 0 && (
              <span className="px-2 py-1 bg-blue-500/10 border border-blue-500/20 rounded-full text-blue-400">
                {result.auto_classified} auto-classified
              </span>
            )}
            {result.flagged_count > 0 && (
              <span className="px-2 py-1 bg-orange-500/10 border border-orange-500/20 rounded-full text-orange-400">
                {result.flagged_count} flagged
              </span>
            )}
            {result.avg_confidence > 0 && (
              <span className="px-2 py-1 bg-surface-hover border border-surface-border rounded-full text-slate-500">
                {(result.avg_confidence * 100).toFixed(0)}% avg confidence
              </span>
            )}
          </div>

          {/* Parse errors (collapsible) */}
          {hasErrors && (
            <div className="mt-3">
              <button
                onClick={() => setShowErrors(p => !p)}
                className="flex items-center gap-2 text-xs text-orange-400 hover:text-orange-300 transition-colors w-full"
              >
                <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                    d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                </svg>
                {plural(result.parse_errors.length, "parse error")}
                <svg
                  className={cn("w-3 h-3 ml-auto transition-transform", showErrors && "rotate-180")}
                  fill="none" viewBox="0 0 24 24" stroke="currentColor"
                >
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
                </svg>
              </button>

              {showErrors && (
                <div className="mt-2 p-3 rounded-lg bg-orange-500/5 border border-orange-500/15 max-h-32 overflow-y-auto scrollbar-none">
                  {result.parse_errors.slice(0, 20).map((e, i) => (
                    <p key={i} className="text-2xs text-orange-300 leading-relaxed">
                      <span className="text-orange-500 font-medium">Row {e.row}:</span> {e.reason}
                    </p>
                  ))}
                  {result.parse_errors.length > 20 && (
                    <p className="text-2xs text-orange-500 mt-1">
                      …and {result.parse_errors.length - 20} more
                    </p>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        <button onClick={reset} className="btn-secondary btn-sm w-full mt-3">
          <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
              d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
          </svg>
          Upload another file
        </button>
      </div>
    );
  }

  // ── Stage: Error ─────────────────────────────────────────────────────────

  return (
    <div className={rootCls}>
      <div className="card p-5 border-red-500/20">
        <div className="flex items-start gap-3 mb-4">
          <div className="w-9 h-9 rounded-xl bg-red-500/15 border border-red-500/20 flex items-center justify-center shrink-0">
            <svg className="w-4 h-4 text-red-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </div>
          <div className="min-w-0">
            <p className="text-sm font-semibold text-red-400">Upload failed</p>
            <p className="text-xs text-slate-400 mt-1 leading-relaxed break-words">{error}</p>
          </div>
        </div>

        <div className="space-y-2">
          <button onClick={reset} className="btn-secondary btn-sm w-full">
            Try again
          </button>
          {onClose && (
            <button onClick={onClose} className="btn-ghost btn-sm w-full text-slate-500">
              Cancel
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
