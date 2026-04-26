/**
 * components/layout/DashboardLayout.tsx
 * Full-featured dashboard shell with collapsible sidebar.
 */
"use client";
import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/router";
import {
  LayoutDashboard, ArrowUpDown, CreditCard, TrendingUp,
  ShieldAlert, Lightbulb, MessageSquare, Settings, Bell, Search,
  ChevronLeft, ChevronRight, LogOut, User, Menu, X, Zap,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { useAuth } from "@/context/AuthContext";

const NAV_ITEMS = [
  { href: "/dashboard",               icon: LayoutDashboard, label: "Overview" },
  { href: "/dashboard/transactions",  icon: ArrowUpDown,     label: "Transactions" },
  { href: "/dashboard/subscriptions", icon: CreditCard,      label: "Subscriptions" },
  { href: "/dashboard/predictions",   icon: TrendingUp,      label: "Predictions" },
  { href: "/dashboard/fraud",         icon: ShieldAlert,     label: "Fraud Alerts" },
  { href: "/dashboard/insights",      icon: Lightbulb,       label: "Insights" },
  { href: "/dashboard/chat",          icon: MessageSquare,   label: "AI Assistant" },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const router = useRouter();
  const [collapsed, setCollapsed]   = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const isActive = (href: string) =>
    href === "/dashboard" ? router.pathname === href : router.pathname.startsWith(href);

  const Sidebar = ({ mobile = false }) => (
    <div className="flex flex-col h-full">
      {/* Logo */}
      <div className={cn("flex items-center gap-3 px-4 h-16 border-b border-surface-border shrink-0",
        collapsed && !mobile && "justify-center px-0")}>
        <div className="w-8 h-8 rounded-lg bg-brand-gradient flex items-center justify-center shrink-0">
          <Zap size={16} className="text-white" />
        </div>
        {(!collapsed || mobile) && (
          <div>
            <p className="font-display font-bold text-sm text-slate-100 leading-none">FinCopilot</p>
            <p className="text-2xs text-slate-500 mt-0.5">AI Financial Assistant</p>
          </div>
        )}
      </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto py-4 px-2 space-y-0.5 scrollbar-none">
        {NAV_ITEMS.map(({ href, icon: Icon, label }) => (
          <Link key={href} href={href} onClick={() => setMobileOpen(false)}
            className={cn(
              "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-all duration-150",
              isActive(href)
                ? "bg-brand-500/15 text-brand-400 border border-brand-500/20"
                : "text-slate-400 hover:text-slate-200 hover:bg-surface-hover",
              collapsed && !mobile && "justify-center px-0 py-3"
            )} title={collapsed && !mobile ? label : undefined}>
            <Icon size={17} className="shrink-0" />
            {(!collapsed || mobile) && <span>{label}</span>}
            {isActive(href) && (!collapsed || mobile) && (
              <div className="ml-auto w-1.5 h-1.5 rounded-full bg-brand-400" />
            )}
          </Link>
        ))}
      </nav>

      {/* Bottom */}
      <div className="border-t border-surface-border p-2 space-y-0.5">
        <Link href="/dashboard/settings"
          className={cn("flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-slate-400 hover:text-slate-200 hover:bg-surface-hover transition-all",
            collapsed && !mobile && "justify-center px-0 py-3")}>
          <Settings size={17} className="shrink-0" />
          {(!collapsed || mobile) && <span>Settings</span>}
        </Link>

        {user && (!collapsed || mobile) && (
          <div className="flex items-center gap-2.5 px-3 py-2 rounded-lg bg-surface-hover mt-1">
            <div className="w-7 h-7 rounded-full bg-brand-500/20 border border-brand-500/30 flex items-center justify-center text-xs font-bold text-brand-400 shrink-0">
              {(user.full_name || user.username)[0]?.toUpperCase()}
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-xs font-medium text-slate-200 truncate">{user.full_name || user.username}</p>
              <p className="text-2xs text-slate-500 truncate">{user.email}</p>
            </div>
            <button onClick={logout} className="p-1 rounded text-slate-500 hover:text-red-400 transition-colors" title="Sign out">
              <LogOut size={13} />
            </button>
          </div>
        )}

        {(collapsed && !mobile) && (
          <button onClick={logout}
            className="flex items-center justify-center w-full py-3 rounded-lg text-slate-500 hover:text-red-400 transition-colors"
            title="Sign out">
            <LogOut size={17} />
          </button>
        )}
      </div>
    </div>
  );

  return (
    <div className="flex h-screen overflow-hidden bg-surface page-grid">
      {/* Desktop sidebar */}
      <aside className={cn("hidden lg:flex flex-col bg-surface-elevated border-r border-surface-border transition-all duration-300 shrink-0 relative z-20",
        collapsed ? "w-16" : "w-64")}>
        <Sidebar />
        <button onClick={() => setCollapsed(p => !p)}
          className="absolute -right-3 top-20 w-6 h-6 rounded-full bg-surface-card border border-surface-border flex items-center justify-center text-slate-400 hover:text-slate-200 transition-all z-30 shadow-card">
          {collapsed ? <ChevronRight size={12} /> : <ChevronLeft size={12} />}
        </button>
      </aside>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="lg:hidden fixed inset-0 z-50 flex">
          <div className="fixed inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setMobileOpen(false)} />
          <aside className="relative flex flex-col w-72 bg-surface-elevated border-r border-surface-border z-10 animate-slide-right">
            <button onClick={() => setMobileOpen(false)} className="absolute top-4 right-4 p-1.5 rounded-lg text-slate-400 hover:text-slate-200 hover:bg-surface-hover">
              <X size={18} />
            </button>
            <Sidebar mobile />
          </aside>
        </div>
      )}

      {/* Main */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        <header className="h-16 bg-surface-elevated border-b border-surface-border flex items-center gap-4 px-4 lg:px-6 shrink-0 z-10">
          <button onClick={() => setMobileOpen(true)} className="lg:hidden p-2 rounded-lg text-slate-400 hover:text-slate-200 hover:bg-surface-hover">
            <Menu size={18} />
          </button>
          <div className="flex-1 min-w-0">
            <h1 className="font-display font-semibold text-slate-100 text-base truncate">
              {NAV_ITEMS.find(n => isActive(n.href))?.label ?? "Dashboard"}
            </h1>
          </div>
          <div className="hidden md:flex items-center gap-2 bg-surface-card border border-surface-border rounded-lg px-3 py-1.5 w-56">
            <Search size={14} className="text-slate-500 shrink-0" />
            <input placeholder="Search…" className="bg-transparent text-sm text-slate-300 placeholder:text-slate-500 focus:outline-none w-full" />
          </div>
          <button className="relative p-2 rounded-lg text-slate-400 hover:text-slate-200 hover:bg-surface-hover transition-colors">
            <Bell size={18} />
            <span className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full bg-brand-500" />
          </button>
          <button className="w-8 h-8 rounded-full bg-brand-500/20 border border-brand-500/30 flex items-center justify-center text-xs font-bold text-brand-400 hover:border-brand-500/60 transition-colors">
            {user ? (user.full_name || user.username)[0]?.toUpperCase() : <User size={14} />}
          </button>
        </header>
        <main className="flex-1 overflow-y-auto">
          <div className="p-4 lg:p-6 max-w-7xl mx-auto">
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
