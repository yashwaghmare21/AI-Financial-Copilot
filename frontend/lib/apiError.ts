/**
 * lib/apiError.ts
 *
 * Typed, discriminated API error hierarchy.
 *
 * Why this matters
 * ────────────────
 *   Raw Axios errors are stringly-typed. Components calling APIs have to
 *   parse `err.response?.data?.detail` manually on every catch block.
 *   This module normalizes every possible failure into one of four shapes
 *   so callers can switch/narrow without defensive coding.
 *
 * Usage
 * ─────
 *   import { parseApiError, isValidationError, ApiError } from "@/lib/apiError";
 *
 *   try { await authApi.login(creds); }
 *   catch (raw) {
 *     const err = parseApiError(raw);
 *     if (isValidationError(err))  showFieldErrors(err.fields);
 *     else if (err.status === 429) showRateLimitToast();
 *     else                         toast.error(err.message);
 *   }
 */

// ─────────────────────────────────────────────────────────────────────────────
// Error shapes
// ─────────────────────────────────────────────────────────────────────────────

/** Generic HTTP error (4xx / 5xx) */
export interface HttpApiError {
  kind:    "http";
  status:  number;
  message: string;
  /** Raw response body from FastAPI (may contain `detail`, `errors`, etc.) */
  body:    unknown;
}

/**
 * FastAPI 422 Unprocessable Entity — Pydantic validation failure.
 * `fields` maps field path (e.g. "body.email") → error message.
 */
export interface ValidationApiError {
  kind:    "validation";
  status:  422;
  message: string;
  fields:  Record<string, string>;
  body:    unknown;
}

/** Network timeout or no response at all */
export interface NetworkApiError {
  kind:    "network";
  status:  0;
  message: string;
  body:    null;
}

/** Request was cancelled by an AbortController */
export interface CancelledApiError {
  kind:    "cancelled";
  status:  0;
  message: "Request cancelled";
  body:    null;
}

export type ApiError =
  | HttpApiError
  | ValidationApiError
  | NetworkApiError
  | CancelledApiError;

// ─────────────────────────────────────────────────────────────────────────────
// Type guards
// ─────────────────────────────────────────────────────────────────────────────

export const isValidationError  = (e: ApiError): e is ValidationApiError => e.kind === "validation";
export const isNetworkError     = (e: ApiError): e is NetworkApiError    => e.kind === "network";
export const isCancelledError   = (e: ApiError): e is CancelledApiError  => e.kind === "cancelled";
export const isHttpError        = (e: ApiError): e is HttpApiError       => e.kind === "http";
export const isAuthError        = (e: ApiError): boolean => e.status === 401;
export const isForbiddenError   = (e: ApiError): boolean => e.status === 403;
export const isNotFoundError    = (e: ApiError): boolean => e.status === 404;
export const isRateLimitError   = (e: ApiError): boolean => e.status === 429;
export const isServerError      = (e: ApiError): boolean => e.status >= 500;

// ─────────────────────────────────────────────────────────────────────────────
// Human-readable status → message mapping
// ─────────────────────────────────────────────────────────────────────────────

const STATUS_MESSAGES: Record<number, string> = {
  400: "Invalid request. Please check your input.",
  401: "Session expired. Please sign in again.",
  403: "You don't have permission to do that.",
  404: "The requested resource was not found.",
  408: "Request timed out. Please try again.",
  409: "A conflict occurred. The resource may already exist.",
  413: "File too large. Please upload a smaller file.",
  422: "Validation failed. Please check your input.",
  429: "Too many requests. Please wait a moment before retrying.",
  500: "Server error. Please try again in a moment.",
  502: "Service temporarily unavailable.",
  503: "Service unavailable. Please try again later.",
};

function extractMessage(body: unknown, status: number): string {
  if (typeof body === "object" && body !== null) {
    const b = body as Record<string, unknown>;
    if (typeof b.detail === "string")   return b.detail;
    if (typeof b.message === "string")  return b.message;
    if (typeof b.error === "string")    return b.error;
    if (typeof b.detail === "object" && b.detail !== null) {
      const d = b.detail as Record<string, unknown>;
      if (typeof d.message === "string") return d.message;
    }
  }
  return STATUS_MESSAGES[status] ?? `Request failed (${status})`;
}

/** Extract Pydantic field errors from a FastAPI 422 body */
function extractFieldErrors(body: unknown): Record<string, string> {
  const fields: Record<string, string> = {};
  if (typeof body !== "object" || body === null) return fields;

  const b = body as Record<string, unknown>;
  const detail = b.detail;

  if (Array.isArray(detail)) {
    for (const item of detail) {
      if (typeof item !== "object" || item === null) continue;
      const { loc, msg } = item as Record<string, unknown>;
      if (Array.isArray(loc) && typeof msg === "string") {
        const path = (loc as string[]).filter(s => s !== "body").join(".");
        if (path) fields[path] = msg;
      }
    }
  }
  return fields;
}

// ─────────────────────────────────────────────────────────────────────────────
// Parser
// ─────────────────────────────────────────────────────────────────────────────

/**
 * Convert any thrown value (Axios error, native Error, string, unknown)
 * into a normalized ApiError.
 */
export function parseApiError(raw: unknown): ApiError {
  // AbortError (fetch or Axios cancel)
  if (raw instanceof Error && (raw.name === "AbortError" || raw.name === "CanceledError")) {
    return { kind: "cancelled", status: 0, message: "Request cancelled", body: null };
  }

  // Axios error with a response
  const axiosErr = raw as {
    response?: { status: number; data: unknown };
    request?:  unknown;
    code?:     string;
    message?:  string;
  };

  if (axiosErr?.response) {
    const { status, data } = axiosErr.response;
    if (status === 422) {
      return {
        kind:    "validation",
        status:  422,
        message: extractMessage(data, 422),
        fields:  extractFieldErrors(data),
        body:    data,
      };
    }
    return {
      kind:    "http",
      status,
      message: extractMessage(data, status),
      body:    data,
    };
  }

  // Axios network error (no response — CORS, timeout, offline)
  if (axiosErr?.request) {
    const isTimeout = axiosErr.code === "ECONNABORTED" || axiosErr.message?.includes("timeout");
    return {
      kind:    "network",
      status:  0,
      message: isTimeout
        ? "Request timed out. Please check your connection."
        : "Network error. Please check your internet connection.",
      body: null,
    };
  }

  // Fallback
  return {
    kind:    "network",
    status:  0,
    message: raw instanceof Error ? raw.message : "An unexpected error occurred.",
    body:    null,
  };
}
