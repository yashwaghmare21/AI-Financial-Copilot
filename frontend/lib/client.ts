/**
 * lib/client.ts — Production Axios instance.
 *
 * Handles:
 *  • JWT injection on every request
 *  • Silent token refresh on 401  (queues concurrent requests during refresh)
 *  • Automatic retry on 429/5xx   (exponential back-off, max 3 attempts)
 *  • Request/response logging      (development only)
 *  • Upload progress via onUploadProgress callback
 *  • AbortSignal passthrough
 */

import axios, {
  AxiosError,
  AxiosInstance,
  AxiosRequestConfig,
  InternalAxiosRequestConfig,
} from "axios";
import Cookies from "js-cookie";

// ── Constants ─────────────────────────────────────────────────────────────────

const BASE_URL   = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const TIMEOUT_MS = 30_000;
const MAX_RETRY  = 3;

/** Requests that should never be retried regardless of status */
const NO_RETRY_METHODS = new Set(["post", "put", "patch", "delete"]);
/** Status codes that SHOULD be retried */
const RETRY_STATUS     = new Set([429, 500, 502, 503, 504]);

// ── Token refresh queue ───────────────────────────────────────────────────────

let isRefreshing = false;
let refreshQueue: Array<(token: string | null) => void> = [];

function processQueue(token: string | null) {
  refreshQueue.forEach(resolve => resolve(token));
  refreshQueue = [];
}

async function attemptTokenRefresh(): Promise<string | null> {
  const refreshToken = Cookies.get("refresh_token");
  if (!refreshToken) return null;

  try {
    // Use a bare axios call (not the intercepted instance) to avoid loop
    const { data } = await axios.post(`${BASE_URL}/api/auth/refresh`, {
      refresh_token: refreshToken,
    });

    const { access_token, refresh_token: newRefresh, expires_in } = data;
    Cookies.set("access_token", access_token, {
      expires: expires_in / 86_400,
      sameSite: "strict",
    });
    if (newRefresh) {
      Cookies.set("refresh_token", newRefresh, {
        expires: 7,
        sameSite: "strict",
      });
    }
    return access_token;
  } catch {
    Cookies.remove("access_token");
    Cookies.remove("refresh_token");
    return null;
  }
}

// ── Retry logic ───────────────────────────────────────────────────────────────

function shouldRetry(error: AxiosError, attempt: number): boolean {
  if (attempt >= MAX_RETRY) return false;
  const method = error.config?.method?.toLowerCase() ?? "";
  if (NO_RETRY_METHODS.has(method)) return false;
  const status = error.response?.status ?? 0;
  return RETRY_STATUS.has(status) || error.code === "ECONNABORTED";
}

function retryDelay(attempt: number, error: AxiosError): number {
  // Honour Retry-After header if present
  const retryAfter = error.response?.headers?.["retry-after"];
  if (retryAfter) return Number(retryAfter) * 1_000;
  // Exponential back-off: 500ms, 1s, 2s
  return Math.min(500 * 2 ** (attempt - 1), 5_000);
}

// ── Axios instance ────────────────────────────────────────────────────────────

const client: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: TIMEOUT_MS,
  headers: { "Content-Type": "application/json" },
});

// ── Request interceptor — attach JWT ─────────────────────────────────────────

client.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = Cookies.get("access_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }

  // Track retry attempt count in config metadata
  (config as any)._retryCount = (config as any)._retryCount ?? 0;

  if (process.env.NODE_ENV === "development") {
    console.debug(`[API] ${config.method?.toUpperCase()} ${config.url}`);
  }

  return config;
});

// ── Response interceptor — refresh + retry ───────────────────────────────────

client.interceptors.response.use(
  response => response,
  async (error: AxiosError) => {
    const config = error.config as InternalAxiosRequestConfig & {
      _retryCount: number;
      _skipRefresh?: boolean;
    };

    // ── 401: attempt silent token refresh ──────────────────────────────────
    if (
      error.response?.status === 401 &&
      !config._skipRefresh &&
      Cookies.get("refresh_token")
    ) {
      if (isRefreshing) {
        // Queue this request until the refresh completes
        return new Promise<string | null>(resolve => {
          refreshQueue.push(resolve);
        }).then(token => {
          if (!token) return redirectToLogin();
          config.headers.Authorization = `Bearer ${token}`;
          config._skipRefresh = true;
          return client(config);
        });
      }

      isRefreshing = true;
      const newToken = await attemptTokenRefresh();
      isRefreshing = false;
      processQueue(newToken);

      if (!newToken) return redirectToLogin();

      config.headers.Authorization = `Bearer ${newToken}`;
      config._skipRefresh = true;
      return client(config);
    }

    // ── 401 without refresh token: redirect ────────────────────────────────
    if (error.response?.status === 401) {
      return redirectToLogin();
    }

    // ── 429 / 5xx: retry with back-off ─────────────────────────────────────
    config._retryCount = (config._retryCount ?? 0) + 1;
    if (shouldRetry(error, config._retryCount)) {
      await new Promise(r => setTimeout(r, retryDelay(config._retryCount, error)));
      return client(config);
    }

    return Promise.reject(error);
  }
);

function redirectToLogin(): never {
  if (typeof window !== "undefined") {
    Cookies.remove("access_token");
    Cookies.remove("refresh_token");
    window.location.href = "/login";
  }
  throw new Error("Unauthenticated");
}

export default client;

// ── Typed helper wrappers ─────────────────────────────────────────────────────

export function get<T>(url: string, cfg?: AxiosRequestConfig): Promise<T> {
  return client.get<T>(url, cfg).then(r => r.data);
}

export function post<T>(
  url: string,
  data?: unknown,
  cfg?: AxiosRequestConfig
): Promise<T> {
  return client.post<T>(url, data, cfg).then(r => r.data);
}

export function put<T>(
  url: string,
  data?: unknown,
  cfg?: AxiosRequestConfig
): Promise<T> {
  return client.put<T>(url, data, cfg).then(r => r.data);
}

export function patch<T>(url: string, data?: unknown): Promise<T> {
  return client.patch<T>(url, data).then(r => r.data);
}

export function del<T>(url: string): Promise<T> {
  return client.delete<T>(url).then(r => r.data);
}

/**
 * Upload a file with progress tracking.
 * @param url       Backend endpoint
 * @param file      File object from input/dropzone
 * @param fieldName FormData field name (default: "file")
 * @param onProgress  Callback receives 0–100
 */
export function upload<T>(
  url: string,
  file: File,
  fieldName = "file",
  onProgress?: (pct: number) => void
): Promise<T> {
  const form = new FormData();
  form.append(fieldName, file);

  return client
    .post<T>(url, form, {
      headers: { "Content-Type": "multipart/form-data" },
      onUploadProgress: evt => {
        if (onProgress && evt.total) {
          onProgress(Math.round((evt.loaded / evt.total) * 100));
        }
      },
    })
    .then(r => r.data);
}
