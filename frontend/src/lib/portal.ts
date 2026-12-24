import { useCallback, useEffect, useState } from "react";
import { ApiError, errorText } from "@/lib/api";
import { getCurrentLang } from "@/lib/i18n";

// The tenant portal has its own session cookie. Nothing here uses the staff session, and no token is readable by scripts.
const BASE = `${process.env.NEXT_PUBLIC_API_URL || "/api/v1"}/portal`;

async function call(path: string, method = "GET", body?: unknown): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { method, headers: { "X-Requested-With": "ERMS-PORTAL", ...(body === undefined ? {} : { "Content-Type": "application/json" }) }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "ERR_NETWORK", getCurrentLang() === "km" ? "មិនអាចភ្ជាប់ទៅម៉ាស៊ីនមេបានទេ" : "Cannot reach the server. Check your connection and try again.");
  }
  if (res.ok) return res;
  const err = (await res.json().catch(() => ({})))?.error ?? {};
  if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("portal:signed-out"));
  throw new ApiError(res.status, err.code || "ERR_API", (getCurrentLang() === "km" && err.message_km) || err.message || `Request failed (${res.status})`, err.details);
}

export async function portalSend<T = unknown>(method: "GET" | "POST" | "PATCH", path: string, body?: unknown): Promise<T> {
  return (await (await call(path, method, body)).json()).data as T;
}

export async function portalFile(path: string, filename: string) {
  const url = URL.createObjectURL(await (await call(path)).blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function usePortal<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const reload = useCallback((): Promise<void> => portalSend<T>("GET", path).then((d) => { setData(d); setError(""); }).catch((e) => setError(errorText(e))), [path]);
  useEffect(() => { void reload(); }, [reload]);
  return { data, error, reload };
}

export interface PortalMe {
  name_en: string; name_km: string | null; tenant_code: string; email: string; language: "en" | "km"; essential_only: boolean; online_payment: boolean; company_en: string; company_km: string; unread: number;
  owed: { currency: string; amount: string; next_due: string }[]; credit: { currency: string; amount: string }[];
  agreements: { id: string; agreement_no: string; status: string; start_date: string; end_date: string | null; property_en: string; property_km: string | null; units: string[]; deposit: string | null; currency: string }[];
}
