/**
 * context/AuthContext.tsx — Global authentication state.
 */
"use client";
import React, { createContext, useContext, useEffect, useState, useCallback } from "react";
import Cookies from "js-cookie";
import { authApi } from "@/lib/api";

interface AuthUser {
  id: number;
  email: string;
  username: string;
  full_name: string | null;
  monthly_income: number;
  currency: string;
  savings_goal: number;
  is_admin: boolean;
}

interface AuthContextValue {
  user: AuthUser | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser]       = useState<AuthUser | null>(null);
  const [isLoading, setLoading] = useState(true);

  const refreshUser = useCallback(async () => {
    try {
      const data = await authApi.me() as AuthUser;
      setUser(data);
    } catch {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    const token = Cookies.get("access_token");
    if (token) {
      refreshUser().finally(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, [refreshUser]);

  const login = async (email: string, password: string) => {
    const res = await authApi.login({ email, password }) as {
      access_token: string; refresh_token: string; expires_in: number;
    };
    Cookies.set("access_token",  res.access_token,  { expires: res.expires_in / 86400, sameSite: "strict" });
    Cookies.set("refresh_token", res.refresh_token, { expires: 7, sameSite: "strict" });
    await refreshUser();
  };

  const logout = async () => {
    const rt = Cookies.get("refresh_token");
    if (rt) {
      try { await authApi.logout(rt); } catch {}
    }
    Cookies.remove("access_token");
    Cookies.remove("refresh_token");
    setUser(null);
    window.location.href = "/login";
  };

  return (
    <AuthContext.Provider value={{
      user, isLoading,
      isAuthenticated: !!user,
      login, logout, refreshUser,
    }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
