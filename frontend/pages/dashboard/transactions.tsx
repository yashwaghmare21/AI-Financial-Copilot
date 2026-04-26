/**
 * pages/dashboard/transactions.tsx
 * Paginated transaction list with filters, inline upload, and classification badges.
 */
import React, { useState, useCallback, useEffect } from "react";
import DashboardLayout from "@/components/layout/DashboardLayout";
import { Card, SectionHeader, EmptyState, Skeleton, Badge, Spinner } from "@/components/ui";
import { transactionApi } from "@/lib/api";
import { fmtCurrency, fmtDate, categoryColour, categoryIcon, cn } from "@/lib/utils";
import { useDropzone } from "react-dropzone";
import toast from "react-hot-toast";
import {
  Upload, Search, Filter, ChevronLeft, ChevronRight,
  ArrowUpDown, AlertTriangle, CheckCircle, X, SlidersHorizontal,
  TrendingDown, TrendingUp, FileText,
} from "lucide-react";
import type { Transaction, TransactionFilters, TransactionPage } from "@/types";

const CATEGORIES = ["Food","Shopping","Travel","Bills","Entertainment","Subscriptions","Health","Education","Transfers","Other"];
const PAGE_SIZE  = 20;

// ── Transaction row ───────────────────────────────────────────────────────────
function TxnRow({ txn, onFlag }: { txn: Transaction; onFlag?: (id: number) => void }) {
  const isDebit = txn.transaction_type === "debit";
  return (
    <tr className="table-row-hover border-b border-surface-border/50 last:border-0">
      <td className="py-3 pl-4 pr-2">
        <div className="flex flex-col">
          <span className="text-sm text-slate-200 font-medium leading-tight truncate max-w-[200px]">
            {txn.description}
          </span>
          {txn.merchant && (
            <span className="text-xs text-slate-500 mt-0.5 truncate max-w-[180px]">{txn.merchant}</span>
          )}
        </div>
      </td>
      <td className="py-3 px-2 hidden md:table-cell">
        <span className="flex items-center gap-1.5 text-xs" style={{ color: categoryColour(txn.category) }}>
          {categoryIcon(txn.category)} {txn.category}
        </span>
      </td>
      <td className="py-3 px-2 text-right">
        <span className={cn("font-medium text-sm num tabular-nums", isDebit ? "text-red-400" : "text-brand-400")}>
          {isDebit ? "−" : "+"}{fmtCurrency(txn.amount, txn.currency)}
        </span>
      </td>
      <td className="py-3 px-2 hidden lg:table-cell">
        <span className="text-xs text-slate-500">{fmtDate(txn.date, "dd MMM")}</span>
      </td>
      <td className="py-3 px-2 hidden xl:table-cell">
        <span className="text-xs text-slate-500 badge badge-muted">
          {(txn.ai_confidence * 100).toFixed(0)}%
        </span>
      </td>
      <td className="py-3 pr-4 pl-2">
        {txn.is_flagged ? (
          <span title="Flagged by fraud detection" className="flex items-center gap-1 text-xs text-orange-400">
            <AlertTriangle size={12} /> Risk
          </span>
        ) : (
          <CheckCircle size={13} className="text-surface-muted" />
        )}
      </td>
    </tr>
  );
}

// ── Upload zone ────────────────────────────────────────────────────────────────
function UploadZone({ onUpload }: { onUpload: () => void }) {
  const [uploading, setUploading] = useState(false);
  const [result, setResult]       = useState<any>(null);

  const onDrop = useCallback(async (files: File[]) => {
    if (!files[0]) return;
    setUploading(true);
    setResult(null);
    try {
      const res = await transactionApi.upload(files[0]) as any;
      setResult(res);
      toast.success(`Imported ${res.inserted} transactions from ${res.bank_detected}`);
      onUpload();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail?.message ?? "Upload failed");
    } finally {
      setUploading(false);
    }
  }, [onUpload]);

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop, accept: { "text/csv": [".csv"] }, maxFiles: 1,
  });

  return (
    <div className="mb-4">
      <div
        {...getRootProps()}
        className={cn(
          "border-2 border-dashed rounded-xl p-6 text-center cursor-pointer transition-all duration-200",
          isDragActive
            ? "border-brand-500 bg-brand-500/5"
            : "border-surface-border hover:border-surface-muted hover:bg-surface-hover"
        )}
      >
        <input {...getInputProps()} />
        {uploading ? (
          <div className="flex flex-col items-center gap-2">
            <Spinner size={24} />
            <p className="text-sm text-slate-400">Parsing and importing…</p>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-2">
            <div className={cn("w-10 h-10 rounded-xl flex items-center justify-center transition-colors",
              isDragActive ? "bg-brand-500/20" : "bg-surface-hover")}>
              <Upload size={18} className={isDragActive ? "text-brand-400" : "text-slate-500"} />
            </div>
            <p className="text-sm font-medium text-slate-300">
              {isDragActive ? "Drop your bank statement" : "Upload bank statement CSV"}
            </p>
            <p className="text-xs text-slate-500">HDFC · SBI · ICICI · Axis · Kotak · generic — auto-detected</p>
          </div>
        )}
      </div>

      {result && (
        <div className="mt-3 p-4 rounded-xl bg-surface-card border border-surface-border text-sm">
          <div className="flex items-center gap-2 mb-2">
            <CheckCircle size={14} className="text-brand-400" />
            <span className="font-medium text-slate-200">Import complete — {result.bank_detected}</span>
          </div>
          <div className="grid grid-cols-3 gap-3 text-xs text-slate-500">
            <div><span className="text-brand-400 font-medium">{result.inserted}</span> inserted</div>
            <div><span className="text-slate-400 font-medium">{result.duplicates_db}</span> duplicates</div>
            <div><span className="text-orange-400 font-medium">{result.skipped}</span> skipped</div>
          </div>
          {result.parse_errors?.length > 0 && (
            <p className="mt-1.5 text-2xs text-orange-400">{result.parse_errors.length} parse errors — check CSV format</p>
          )}
        </div>
      )}
    </div>
  );
}

export default function TransactionsPage() {
  const [data,     setData]     = useState<TransactionPage | null>(null);
  const [loading,  setLoading]  = useState(true);
  const [page,     setPage]     = useState(1);
  const [showUpload, setUpload] = useState(false);
  const [showFilter, setFilter] = useState(false);
  const [filters,  setFilters]  = useState<TransactionFilters>({});
  const [search,   setSearch]   = useState("");

  const fetchTxns = async (p = 1, f: TransactionFilters = filters) => {
    setLoading(true);
    try {
      const params: TransactionFilters = { page: p, page_size: PAGE_SIZE, ...f };
      if (search) (params as any).merchant = search;
      const res = await transactionApi.list(params) as TransactionPage;
      setData(res);
    } catch { toast.error("Failed to load transactions"); }
    finally { setLoading(false); }
  };

  useEffect(() => { fetchTxns(page); }, [page]);

  const applyFilter = (key: keyof TransactionFilters, val: string) => {
    const newF = { ...filters, [key]: val || undefined };
    setFilters(newF);
    setPage(1);
    fetchTxns(1, newF);
  };

  const clearFilters = () => {
    setFilters({});
    setSearch("");
    setPage(1);
    fetchTxns(1, {});
  };

  const hasFilters = Object.keys(filters).length > 0 || !!search;

  return (
    <DashboardLayout>
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <SectionHeader title="Transactions" subtitle={data ? `${data.total.toLocaleString()} total` : "Loading…"} />
        <div className="flex items-center gap-2">
          <button onClick={() => setFilter(p => !p)} className={cn("btn-secondary btn-sm", showFilter && "border-brand-500/40 text-brand-400")}>
            <SlidersHorizontal size={13} /> Filters {hasFilters && <span className="badge-green text-2xs px-1.5">on</span>}
          </button>
          <button onClick={() => setUpload(p => !p)} className={cn("btn-secondary btn-sm", showUpload && "border-brand-500/40 text-brand-400")}>
            <Upload size={13} /> Upload
          </button>
        </div>
      </div>

      {/* Upload dropzone */}
      {showUpload && <UploadZone onUpload={() => { fetchTxns(1); setUpload(false); }} />}

      {/* Filters */}
      {showFilter && (
        <div className="mb-4 p-4 card grid grid-cols-2 md:grid-cols-4 gap-3">
          <div>
            <label className="label">Category</label>
            <select className="input-base" value={filters.category ?? ""} onChange={e => applyFilter("category", e.target.value)}>
              <option value="">All</option>
              {CATEGORIES.map(c => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div>
            <label className="label">Type</label>
            <select className="input-base" value={filters.transaction_type ?? ""} onChange={e => applyFilter("transaction_type", e.target.value)}>
              <option value="">All</option>
              <option value="debit">Debit</option>
              <option value="credit">Credit</option>
            </select>
          </div>
          <div>
            <label className="label">From</label>
            <input type="date" className="input-base" value={filters.date_from ?? ""}
              onChange={e => applyFilter("date_from", e.target.value)} />
          </div>
          <div>
            <label className="label">To</label>
            <input type="date" className="input-base" value={filters.date_to ?? ""}
              onChange={e => applyFilter("date_to", e.target.value)} />
          </div>
          {hasFilters && (
            <div className="col-span-full flex justify-end">
              <button onClick={clearFilters} className="btn-ghost btn-sm text-xs">
                <X size={12} /> Clear all filters
              </button>
            </div>
          )}
        </div>
      )}

      {/* Search bar */}
      <div className="flex items-center gap-2 mb-4">
        <div className="flex items-center gap-2 flex-1 bg-surface-card border border-surface-border rounded-lg px-3 py-2">
          <Search size={14} className="text-slate-500 shrink-0" />
          <input
            placeholder="Search by merchant…"
            className="bg-transparent text-sm text-slate-300 placeholder:text-slate-500 focus:outline-none flex-1"
            value={search}
            onChange={e => setSearch(e.target.value)}
            onKeyDown={e => e.key === "Enter" && fetchTxns(1)}
          />
          {search && <button onClick={() => { setSearch(""); fetchTxns(1, filters); }}><X size={13} className="text-slate-500 hover:text-slate-300" /></button>}
        </div>
        <button onClick={() => fetchTxns(1)} className="btn-primary btn-sm px-4">Search</button>
      </div>

      {/* Table */}
      <Card padding="none">
        {loading ? (
          <div className="p-5 space-y-3">
            {Array.from({ length: 8 }).map((_, i) => (
              <div key={i} className="flex gap-3 items-center">
                <Skeleton className="h-4 w-48 rounded" />
                <Skeleton className="h-4 w-20 rounded ml-auto" />
                <Skeleton className="h-4 w-24 rounded" />
                <Skeleton className="h-4 w-16 rounded" />
              </div>
            ))}
          </div>
        ) : data?.items?.length ? (
          <>
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-surface-border">
                    {["Description", "Category", "Amount", "Date", "Confidence", "Fraud"].map(h => (
                      <th key={h} className={cn(
                        "text-left py-3 text-2xs font-semibold text-slate-500 uppercase tracking-wide",
                        h === "Description"  && "pl-4 pr-2",
                        h === "Amount"       && "px-2 text-right",
                        h === "Category"     && "px-2 hidden md:table-cell",
                        h === "Date"         && "px-2 hidden lg:table-cell",
                        h === "Confidence"   && "px-2 hidden xl:table-cell",
                        h === "Fraud"        && "pr-4 pl-2",
                      )}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.items.map(txn => <TxnRow key={txn.id} txn={txn} />)}
                </tbody>
              </table>
            </div>

            {/* Pagination */}
            <div className="flex items-center justify-between px-4 py-3 border-t border-surface-border">
              <p className="text-xs text-slate-500">
                {((page - 1) * PAGE_SIZE) + 1}–{Math.min(page * PAGE_SIZE, data.total)} of {data.total.toLocaleString()}
              </p>
              <div className="flex items-center gap-1">
                <button onClick={() => setPage(p => p - 1)} disabled={page <= 1} className="btn-ghost btn-icon disabled:opacity-30">
                  <ChevronLeft size={15} />
                </button>
                <span className="text-xs text-slate-400 px-2">Page {page}</span>
                <button onClick={() => setPage(p => p + 1)} disabled={!data.has_next} className="btn-ghost btn-icon disabled:opacity-30">
                  <ChevronRight size={15} />
                </button>
              </div>
            </div>
          </>
        ) : (
          <EmptyState
            icon={<ArrowUpDown size={28} />}
            title="No transactions found"
            description={hasFilters ? "Try removing filters or uploading a bank statement." : "Upload a bank statement CSV to get started."}
            action={<button onClick={() => setUpload(true)} className="btn-primary btn-sm"><Upload size={13} /> Upload CSV</button>}
            className="py-16"
          />
        )}
      </Card>
    </DashboardLayout>
  );
}
