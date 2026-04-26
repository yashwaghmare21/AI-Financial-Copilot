/**
 * hooks/useAuth.ts — Auth state management using React context pattern.
 */
"use client";
import { createContext, useContext, useState, useEffect, ReactNode } from "react";
import Cookies from "js-cookie";
import { authApi } from "@/lib/api";

interface User {
  id: number;
  email: string;
  username: string;
  full_name?: string;
  monthly_income: number;
}

interface AuthCtx {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (data: object) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = Cookies.get("access_token");
    if (token) {
      authApi.me()
        .then((r) => setUser(r.data))
        .catch(() => Cookies.remove("access_token"))
        .finally(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, []);

  const login = async (email: string, password: string) => {
    const { data } = await authApi.login({ email, password });
    Cookies.set("access_token", data.access_token, { expires: 1 });
    const profile = await authApi.me();
    setUser(profile.data);
  };

  const signup = async (formData: object) => {
    const { data } = await authApi.signup(formData);
    Cookies.set("access_token", data.access_token, { expires: 1 });
    const profile = await authApi.me();
    setUser(profile.data);
  };

  const logout = () => {
    Cookies.remove("access_token");
    setUser(null);
    window.location.href = "/login";
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, signup, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
