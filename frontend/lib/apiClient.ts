/**
 * lib/apiClient.ts
 *
 * Production Axios instance with:
 *   • Automatic JWT token refresh with request queue
 *   • Exponential back-off retry (network errors + 5xx)
 *   • Upload progress via onUploadProgress
 *   • AbortSignal / cancellation helpers
 *   • Normalised errors via parseApiError
 *
 * Exports
 * ───────
 *   apiClient          — configured Axios instance (default export)
 *   get / post / patch / put / del  — typed convenience wrappers
 *   upload             — multipart/form-data with progress callback
 *   streamUrl          — build a full SSE URL (no Axios, native fetch)
 */
import axios, {
  AxiosInstance,
  AxiosRequestConfig,
  AxiosResponse,
  InternalAxiosRequestConfig,
} from "axios";
import Cookies from "js-cookie";
import { parseApiError } from "@/lib/apiError";

// ─────────────────────────────────────────────────────────────────────────────
// Constants
// ─────────────────────────────────────────────────────────────────────────────

const BASE_URL  = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const TIMEOUT   = 30_000;    // 30 s default
const MAX_RETRY = 3;

// Status codes that are safe to retry
const RETRY_STATUSES = new Set([408, 429, 500, 502, 503, 504]);

// ─────────────────────────────────────────────────────────────────────────────
// Token refresh state
// ─────────────────────────────────────────────────────────────────────────────

/** While a refresh is in-flight, all new 401s queue here. */
let isRefreshing       = false;
let refreshSubscribers: Array<(token: string) => void> = [];

function onRefreshed(token: string) {
  refreshSubscribers.forEach(cb => cb(token));
  refreshSubscribers = [];
}

function subscribeToRefresh(cb: (token: string) => void) {
  refreshSubscribers.push(cb);
}

async function tryRefreshToken(): Promise<string | null> {
  const rt = Cookies.get("refresh_token");
  if (!rt) return null;

  try {
    const res = await axios.post<{ access_token: string; refresh_token: string; expires_in: number }>(
      `${BASE_URL}/api/auth/refresh`,
      { refresh_token: rt },
    );
    const { access_token, refresh_token, expires_in } = res.data;
    Cookies.set("access_token",  access_token,  { expires: expires_in / 86400, sameSite: "strict" });
    Cookies.set("refresh_token", refresh_token, { expires: 7,                  sameSite: "strict" });
    return access_token;
  } catch {
    return null;
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Retry helper
// ─────────────────────────────────────────────────────────────────────────────

function sleep(ms: number) {
  return new Promise(r => setTimeout(r, ms));
}

// ─────────────────────────────────────────────────────────────────────────────
// Axios instance
// ─────────────────────────────────────────────────────────────────────────────

const apiClient: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: TIMEOUT,
  headers: { "Content-Type": "application/json" },
});

// ── Request interceptor — attach JWT ──────────────────────────────────────────
apiClient.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = Cookies.get("access_token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

// ── Response interceptor — refresh + retry ───────────────────────────────────
apiClient.interceptors.response.use(
  (res: AxiosResponse) => res,

  async (error) => {
    const originalReq = error.config as InternalAxiosRequestConfig & {
      _retryCount?: number;
      _retried401?: boolean;
    };

    if (!originalReq) return Promise.reject(parseApiError(error));

    // ── 401 → attempt token refresh ──────────────────────────────────────
    if (
      error.response?.status === 401 &&
      !originalReq._retried401
    ) {
      originalReq._retried401 = true;

      if (isRefreshing) {
        // Enqueue — wait for refresh to complete then retry
        return new Promise<AxiosResponse>((resolve, reject) => {
          subscribeToRefresh(async (newToken) => {
            originalReq.headers.Authorization = `Bearer ${newToken}`;
            try {
              resolve(await apiClient(originalReq));
            } catch (e) {
              reject(parseApiError(e));
            }
          });
        });
      }

      isRefreshing = true;
      const newToken = await tryRefreshToken();
      isRefreshing  = false;

      if (newToken) {
        onRefreshed(newToken);
        originalReq.headers.Authorization = `Bearer ${newToken}`;
        return apiClient(originalReq);
      }

      // Refresh failed → wipe session and redirect
      refreshSubscribers = [];
      Cookies.remove("access_token");
      Cookies.remove("refresh_token");
      if (typeof window !== "undefined") window.location.href = "/login";
      return Promise.reject(parseApiError(error));
    }

    // ── Network + 5xx → exponential back-off retry ────────────────────────
    const retryCount = originalReq._retryCount ?? 0;
    const isRetryable =
      retryCount < MAX_RETRY &&
      (
        !error.response ||                               // network error
        RETRY_STATUSES.has(error.response.status)        // retryable status
      ) &&
      // Only retry idempotent methods
      ["GET", "HEAD", "OPTIONS", "PUT"].includes(
        (originalReq.method ?? "").toUpperCase()
      );

    if (isRetryable) {
      originalReq._retryCount = retryCount + 1;
      const delay = Math.min(1000 * 2 ** retryCount, 8_000); // 1s, 2s, 4s, max 8s
      await sleep(delay);
      return apiClient(originalReq);
    }

    return Promise.reject(parseApiError(error));
  }
);

// ─────────────────────────────────────────────────────────────────────────────
// Typed convenience wrappers
// ─────────────────────────────────────────────────────────────────────────────

export function get<T = unknown>(
  url: string,
  config?: AxiosRequestConfig
): Promise<T> {
  return apiClient.get<T>(url, config).then(r => r.data);
}

export function post<T = unknown>(
  url: string,
  data?: unknown,
  config?: AxiosRequestConfig
): Promise<T> {
  return apiClient.post<T>(url, data, config).then(r => r.data);
}

export function patch<T = unknown>(
  url: string,
  data?: unknown,
  config?: AxiosRequestConfig
): Promise<T> {
  return apiClient.patch<T>(url, data, config).then(r => r.data);
}

export function put<T = unknown>(
  url: string,
  data?: unknown,
  config?: AxiosRequestConfig
): Promise<T> {
  return apiClient.put<T>(url, data, config).then(r => r.data);
}

export function del<T = unknown>(
  url: string,
  config?: AxiosRequestConfig
): Promise<T> {
  return apiClient.delete<T>(url, config).then(r => r.data);
}

// ─────────────────────────────────────────────────────────────────────────────
// Multipart upload with progress
// ─────────────────────────────────────────────────────────────────────────────

export interface UploadOptions {
  /** 0–100 progress callback */
  onProgress?: (pct: number) => void;
  /** AbortSignal for cancellation */
  signal?: AbortSignal;
}

export function upload<T = unknown>(
  url: string,
  file: File,
  fieldName = "file",
  options?: UploadOptions
): Promise<T> {
  const form = new FormData();
  form.append(fieldName, file);

  return apiClient.post<T>(url, form, {
    headers:            { "Content-Type": "multipart/form-data" },
    signal:             options?.signal,
    onUploadProgress:   options?.onProgress
      ? (ev) => {
          if (ev.total) {
            options.onProgress!(Math.round((ev.loaded / ev.total) * 100));
          }
        }
      : undefined,
  }).then(r => r.data);
}

// ─────────────────────────────────────────────────────────────────────────────
// SSE stream URL helper (native fetch, not Axios)
// ─────────────────────────────────────────────────────────────────────────────

/**
 * Returns the full stream URL with the current auth token in the
 * Authorization header (via native fetch, since Axios doesn't support SSE).
 *
 * Usage:
 *   const url = streamUrl("/api/chat/stream");
 *   const res = await fetch(url, { method: "POST", headers: getAuthHeaders(), body: ... });
 */
export function streamUrl(path: string): string {
  return `${BASE_URL}${path}`;
}

export function getAuthHeaders(): Record<string, string> {
  const token = Cookies.get("access_token");
  return {
    "Content-Type":  "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
}

export default apiClient;
