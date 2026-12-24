import { getCurrentLang } from "@/lib/i18n";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

// The access token lives only in memory; the refresh token is an HttpOnly cookie that scripts cannot read.
let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export interface FieldIssue {
  field: string;
  message_en: string;
  message_km?: string;
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: unknown) {
    super(message);
  }
}

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

async function doRefresh(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/auth/refresh`, { method: "POST", headers: { "X-Requested-With": "ERMS" } });
    accessToken = res.ok ? (await res.json()).data.access_token : null;
    return res.ok;
  } catch {
    return false;
  }
}

/** One refresh at a time in this tab, and across tabs, because every refresh replaces the cookie. */
export function refreshSession(): Promise<boolean> {
  if (!refreshing) {
    const locked = async (): Promise<boolean> => (navigator.locks ? await navigator.locks.request("erms-refresh", doRefresh) : await doRefresh());
    refreshing = locked().finally(() => {
      refreshing = null;
    });
  }
  return refreshing;
}

async function send(path: string, options: RequestInit = {}): Promise<Response> {
  const attempt = () => {
    const headers = new Headers(options.headers);
    if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json");
    if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
    return fetch(`${API_BASE}${path}`, { ...options, headers });
  };
  let res: Response;
  try {
    res = await attempt();
    if (res.status === 401 && path !== "/auth/login") {
      if (await refreshSession()) res = await attempt();
      else window.dispatchEvent(new Event("erms:signed-out"));
    }
  } catch {
    throw new ApiError(0, "ERR_NETWORK", getCurrentLang() === "km" ? "មិនអាចភ្ជាប់ទៅម៉ាស៊ីនមេបានទេ" : "Cannot reach the server. Check your connection and try again.");
  }
  if (res.ok) return res;
  const err = (await res.json().catch(() => ({})))?.error ?? {};
  const message = (getCurrentLang() === "km" && err.message_km) || err.message || `Request failed (${res.status})`;
  throw new ApiError(res.status, err.code || "ERR_API", message, err.details);
}

export async function apiFetch<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  return (await (await send(path, options)).json()).data as T;
}

// One key per request that is still open. A second click or a retry after a lost answer sends the same key, so the server
// does the work once (SRS 17.1). randomUUID exists only on HTTPS and localhost, hence getRandomValues.
const openKeys = new Map<string, string>();
const newKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");

async function sendOnce<T>(path: string, options: RequestInit): Promise<T> {
  const id = `${path} ${options.body ?? ""}`;
  const key = openKeys.get(id) ?? newKey();
  openKeys.set(id, key);
  try {
    const out = await apiFetch<T>(path, { ...options, headers: { ...(options.headers as Record<string, string>), "Idempotency-Key": key } });
    openKeys.delete(id);
    return out;
  } catch (e) {
    if (e instanceof ApiError && e.status >= 400 && e.status < 500) openKeys.delete(id); // refused: nothing was done
    throw e;
  }
}

/** JSON body helper. `version` is sent as If-Match for records with optimistic locking. */
export function apiSend<T = unknown>(method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown, version?: number): Promise<T> {
  const options = {
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
    headers: version === undefined ? undefined : { "If-Match": String(version) },
  };
  return method === "POST" ? sendOnce<T>(path, options) : apiFetch<T>(path, options);
}

export interface PageMeta {
  totals?: { currency: string; total: string; outstanding: string }[];
  page: number;
  page_size: number;
  total: number;
}

export async function apiFetchPage<T = unknown>(path: string): Promise<{ data: T[]; meta: PageMeta }> {
  const json = await (await send(path)).json();
  return { data: json.data, meta: json.meta };
}

export async function downloadFile(path: string, filename: string) {
  save(await (await send(path)).blob(), filename);
}

export function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
}

function save(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/** Asks for a file by POST. Returns false when the server makes it later in the background. */
export async function exportFile(path: string, body: unknown, filename: string): Promise<boolean> {
  const res = await send(path, { method: "POST", body: JSON.stringify(body) });
  if (res.headers.get("content-type")?.startsWith("application/json")) return false;
  save(await res.blob(), filename);
  return true;
}
