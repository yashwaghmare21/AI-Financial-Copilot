/**
 * components/upload/CsvUploadZone.tsx
 * Standalone drag-and-drop CSV upload component with result display.
 */
import React, { useCallback, useState } from "react";
import { useDropzone } from "react-dropzone";
import toast from "react-hot-toast";
import { transactionApi } from "@/lib/api";
import { fmtCurrency, cn } from "@/lib/utils";
import { Upload, CheckCircle, AlertCircle, X, FileText, RefreshCw } from "lucide-react";
import { Spinner } from "@/components/ui";

interface UploadResult {
  bank_detected: string;
  inserted: number;
  duplicates_db: number;
  skipped: number;
  total_debit: number;
  total_credit: number;
  parse_errors: Array<{ row: number; reason: string }>;
  processing_ms: number;
  parsed_rows: number;
}

interface Props {
  onSuccess?: (result: UploadResult) => void;
  compact?: boolean;
  className?: string;
}

export default function CsvUploadZone({ onSuccess, compact = false, className }: Props) {
  const [status,   setStatus]   = useState<"idle" | "uploading" | "success" | "error">("idle");
  const [result,   setResult]   = useState<UploadResult | null>(null);
  const [fileName, setFileName] = useState<string | null>(null);

  const reset = () => { setStatus("idle"); setResult(null); setFileName(null); };

  const onDrop = useCallback(async (accepted: File[], rejected: File[]) => {
    if (rejected.length) { toast.error("Only CSV files are accepted"); return; }
    const file = accepted[0];
    if (!file) return;

    setFileName(file.name);
    setStatus("uploading");
    setResult(null);

    try {
      const res = await transactionApi.upload(file) as unknown as UploadResult;
      setResult(res);
      setStatus("success");
      toast.success(`Imported ${res.inserted} transactions from ${res.bank_detected}`);
      onSuccess?.(res);
    } catch (err: any) {
      setStatus("error");
      const msg = err?.response?.data?.detail?.message ?? err?.response?.data?.detail ?? "Upload failed";
      toast.error(typeof msg === "string" ? msg : "Upload failed. Check the file format.");
    }
  }, [onSuccess]);

  const { getRootProps, getInputProps, isDragActive, isDragReject } = useDropzone({
    onDrop,
    accept: { "text/csv": [".csv"], "application/vnd.ms-excel": [".csv"] },
    maxFiles: 1,
    disabled: status === "uploading",
  });

  return (
    <div className={cn("w-full", className)}>
      {/* Drop zone */}
      {(status === "idle" || status === "uploading") && (
        <div
          {...getRootProps()}
          className={cn(
            "border-2 border-dashed rounded-xl transition-all duration-200 cursor-pointer",
            compact ? "p-4" : "p-8",
            isDragActive && !isDragReject && "border-brand-500 bg-brand-500/5 scale-[1.01]",
            isDragReject                   && "border-red-500 bg-red-500/5",
            !isDragActive && !isDragReject && "border-surface-border hover:border-surface-muted hover:bg-surface-hover",
            status === "uploading"         && "pointer-events-none opacity-70"
          )}
        >
          <input {...getInputProps()} />
          <div className="flex flex-col items-center gap-3 text-center">
            <div className={cn(
              "rounded-2xl flex items-center justify-center transition-colors",
              compact ? "w-10 h-10" : "w-14 h-14",
              isDragActive ? "bg-brand-500/20" : "bg-surface-hover"
            )}>
              {status === "uploading"
                ? <Spinner size={compact ? 18 : 24} />
                : <Upload size={compact ? 18 : 24} className={isDragActive ? "text-brand-400" : "text-slate-500"} />
              }
            </div>

            <div>
              <p className={cn("font-medium text-slate-300", compact ? "text-xs" : "text-sm")}>
                {status === "uploading"
                  ? `Processing ${fileName}…`
                  : isDragActive
                    ? "Drop your bank statement here"
                    : "Upload bank statement CSV"
                }
              </p>
              {!compact && status !== "uploading" && (
                <p className="text-xs text-slate-500 mt-1">
                  Auto-detects: HDFC · SBI · ICICI · Axis · Kotak · Yes Bank · and more
                </p>
              )}
              {!compact && status !== "uploading" && (
                <p className="text-2xs text-slate-600 mt-1">
                  Click to browse or drag & drop · .csv files only · max 10 MB
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Success result */}
      {status === "success" && result && (
        <div className="card p-5 border-brand-500/20">
          <div className="flex items-start justify-between mb-4">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-lg bg-brand-500/15 flex items-center justify-center">
                <CheckCircle size={16} className="text-brand-400" />
              </div>
              <div>
                <p className="text-sm font-semibold text-slate-200">Import successful</p>
                <p className="text-xs text-slate-500">{result.bank_detected} · {fileName}</p>
              </div>
            </div>
            <button onClick={reset} className="p-1 text-slate-500 hover:text-slate-300 transition-colors">
              <X size={14} />
            </button>
          </div>

          <div className="grid grid-cols-3 gap-3 mb-4">
            {[
              { label: "Inserted",   value: result.inserted,     colour: "text-brand-400" },
              { label: "Duplicates", value: result.duplicates_db, colour: "text-slate-400" },
              { label: "Skipped",    value: result.skipped,       colour: "text-orange-400" },
            ].map(s => (
              <div key={s.label} className="bg-surface-hover rounded-lg p-3 text-center">
                <p className={cn("text-lg font-bold num", s.colour)}>{s.value}</p>
                <p className="text-2xs text-slate-500 mt-0.5">{s.label}</p>
              </div>
            ))}
          </div>

          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>{result.parsed_rows} rows parsed · {result.processing_ms}ms</span>
            <button onClick={reset} className="btn-secondary btn-sm text-xs">
              <RefreshCw size={11} /> Upload another
            </button>
          </div>

          {result.parse_errors?.length > 0 && (
            <div className="mt-3 p-3 rounded-lg bg-orange-500/10 border border-orange-500/20">
              <p className="text-xs text-orange-400 font-medium mb-1">
                <AlertCircle size={11} className="inline mr-1" />
                {result.parse_errors.length} parse error{result.parse_errors.length > 1 ? "s" : ""}
              </p>
              <div className="space-y-0.5 max-h-24 overflow-y-auto">
                {result.parse_errors.slice(0, 5).map((e, i) => (
                  <p key={i} className="text-2xs text-orange-300">Row {e.row}: {e.reason}</p>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Error state */}
      {status === "error" && (
        <div className="card p-5 border-red-500/20">
          <div className="flex items-center gap-2.5 mb-3">
            <div className="w-8 h-8 rounded-lg bg-red-500/15 flex items-center justify-center">
              <AlertCircle size={16} className="text-red-400" />
            </div>
            <div>
              <p className="text-sm font-semibold text-red-400">Upload failed</p>
              <p className="text-xs text-slate-500">Check the file format and try again</p>
            </div>
          </div>
          <button onClick={reset} className="btn-secondary btn-sm w-full">
            <RefreshCw size={12} /> Try again
          </button>
        </div>
      )}
    </div>
  );
}
