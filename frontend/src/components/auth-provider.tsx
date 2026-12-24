"use client";

import React, { createContext, useCallback, useContext, useEffect, useLayoutEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { apiFetch, apiSend, refreshSession, setAccessToken } from "@/lib/api";
import { setFormats } from "@/lib/format";
import { DICTIONARY, Lang, setCurrentLang, translate, tStatus } from "@/lib/i18n";

export interface BranchOption {
  id: string;
  code: string;
  name_en: string;
  name_km?: string;
}

export interface UserProfile {
  id: string;
  username: string;
  email: string;
  full_name_en: string;
  full_name_km?: string;
  phone: string | null;
  role_codes: string[];
  role_name_en: string;
  role_name_km?: string;
  preferred_lang: Lang;
  mfa_enabled: boolean;
  mfa_setup_required: boolean;
  permissions: Record<string, Record<string, boolean>>;
}

export interface PublicSettings {
  company_name_en: string | null;
  company_name_km: string | null;
  exchange_rate_khr: string | null;
  exchange_rate_date: string | null;
  date_format: string;
  number_format: string;
  timezone: string;
  collect_gender: boolean;
  collect_date_of_birth: boolean;
  max_upload_mb: number;
  assets_enabled: boolean;
  portal_enabled: boolean;
}

const PUBLIC_PATHS = ["/login", "/reset-password", "/activate"];
/** Pages without a staff session. The tenant portal has its own. */
export const isPublic = (path: string) => PUBLIC_PATHS.includes(path) || path === "/portal" || path.startsWith("/portal/");

interface AuthContextValue {
  user: UserProfile | null;
  loading: boolean;
  lang: Lang;
  setLang: (l: Lang) => void;
  settings: PublicSettings | null;
  /** English or Khmer text of a record, whichever fits the interface language. */
  pick: (en?: string | null, km?: string | null) => string;
  branches: BranchOption[];
  activeBranchId: string;
  setActiveBranchId: (id: string) => void;
  t: (typeof DICTIONARY)["en"] | (typeof DICTIONARY)["km"];
  tr: (text: string, vars?: Record<string, string | number | null | undefined>) => string;
  ts: (status: string) => string;
  can: (module: string, action?: string) => boolean;
  login: (username: string, password: string, totpCode?: string) => Promise<boolean>;
  logout: () => Promise<void>;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState(true);
  // The server renders English; the saved language is applied before the first paint, after hydration.
  const [lang, setLangState] = useState<Lang>("en");
  const [langRead, setLangRead] = useState(false);
  useLayoutEffect(() => {
    try {
      const saved = localStorage.getItem("app.lang");
      if (saved === "km" || saved === "en") setLangState(saved);
    } catch {
      // storage is blocked: stay with English
    }
    setLangRead(true);
  }, []);
  const [settings, setSettings] = useState<PublicSettings | null>(null);
  const [branches, setBranches] = useState<BranchOption[]>([]);
  const [activeBranchId, setActiveBranchIdState] = useState<string>(() => {
    if (typeof window !== "undefined") {
      return localStorage.getItem("app.branch") || "";
    }
    return "";
  });
  const pathname = usePathname();
  const router = useRouter();

  const setActiveBranchId = useCallback((id: string) => {
    setActiveBranchIdState(id);
    try {
      if (id) localStorage.setItem("app.branch", id);
      else localStorage.removeItem("app.branch");
    } catch {
      // ignore
    }
  }, []);

  const loadAuxContext = useCallback(async () => {
    try {
      const [cfg, list] = await Promise.all([apiFetch<PublicSettings>("/settings/public"), apiFetch<BranchOption[]>("/branches")]);
      setFormats(cfg);
      setSettings(cfg);
      setBranches(list);
      setActiveBranchIdState((id) => (list.some((b) => b.id === id) ? id : ""));
    } catch {
      // Not available before two-step sign-in is set up; pages show their own errors.
    }
  }, []);

  const applyProfile = useCallback(
    async (me: UserProfile) => {
      if (me.preferred_lang === "km" || me.preferred_lang === "en") {
        setCurrentLang(me.preferred_lang);
        setLangState(me.preferred_lang);
      }
      await loadAuxContext();
      setUser(me);
    },
    [loadAuxContext]
  );

  const refreshProfile = useCallback(async () => {
    await applyProfile(await apiFetch<UserProfile>("/auth/me"));
  }, [applyProfile]);

  useEffect(() => {
    if (!langRead) return;
    setCurrentLang(lang);
    try {
      localStorage.setItem("app.lang", lang);
    } catch {
      // ignore
    }
  }, [lang, langRead]);

  // A page load has no access token yet: the session cookie gives a new one.
  useEffect(() => {
    const restore = async () => {
      if (!isPublic(window.location.pathname) && (await refreshSession())) {
        await refreshProfile().catch(() => undefined);
      }
      setLoading(false);
    };
    restore();
    const signedOut = () => setUser(null);
    window.addEventListener("erms:signed-out", signedOut);
    return () => window.removeEventListener("erms:signed-out", signedOut);
  }, [refreshProfile]);

  useEffect(() => {
    if (!loading && !user && !isPublic(pathname)) router.replace("/login");
    if (user?.mfa_setup_required && pathname !== "/account") router.replace("/account");
  }, [loading, user, pathname, router]);

  const setLang = async (l: Lang) => {
    setLangState(l);
    setCurrentLang(l);
    if (user) {
      try {
        await apiSend("PATCH", "/auth/me/language", { preferred_lang: l });
      } catch {
        // non-blocking
      }
    }
  };

  const tr = useCallback(
    (text: string, vars?: Record<string, string | number | null | undefined>) => translate(text, lang, vars),
    [lang]
  );

  const ts = useCallback((status: string) => tStatus(status, lang), [lang]);

  const can = useCallback(
    (module: string, action = "view"): boolean => {
      return Boolean(user?.permissions?.[module]?.[`can_${action}`]);
    },
    [user]
  );

  const pick = useCallback((en?: string | null, km?: string | null) => (lang === "km" ? km || en : en || km) || "", [lang]);

  const login = async (username: string, password: string, totpCode?: string): Promise<boolean> => {
    const res = await apiFetch<{
      mfa_required?: boolean;
      access_token?: string;
      user?: UserProfile;
    }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password, ...(totpCode ? { totp_code: totpCode } : {}) }),
    });
    if (res.mfa_required) {
      return true;
    }
    if (res.access_token && res.user) {
      setAccessToken(res.access_token);
      await applyProfile(res.user);
      router.replace("/");
    }
    return false;
  };

  const logout = async () => {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    setAccessToken(null);
    setUser(null);
    router.push("/login");
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        lang,
        setLang,
        settings,
        pick,
        branches,
        activeBranchId,
        setActiveBranchId,
        t: DICTIONARY[lang],
        tr,
        ts,
        can,
        login,
        logout,
        refreshProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
