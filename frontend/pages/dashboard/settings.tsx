/**
 * pages/dashboard/settings.tsx — User settings: profile, income, password, account.
 */
import React, { useEffect, useState } from "react";
import DashboardLayout from "@/components/layout/DashboardLayout";
import { Card, SectionHeader, Divider, Spinner } from "@/components/ui";
import { authApi } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";
import { cn, getInitials } from "@/lib/utils";
import toast from "react-hot-toast";
import { User, Lock, Trash2, Save, LogOut, Shield, Eye, EyeOff } from "lucide-react";

function Section({ title, icon, children }: { title: string; icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <Card className="mb-4">
      <div className="flex items-center gap-2.5 mb-5">
        <div className="p-1.5 rounded-lg bg-surface-hover text-slate-400">{icon}</div>
        <h2 className="font-display font-semibold text-base text-slate-100">{title}</h2>
      </div>
      {children}
    </Card>
  );
}

function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <div className="grid md:grid-cols-3 gap-3 items-start py-4 border-b border-surface-border/50 last:border-0">
      <div>
        <label className="text-sm font-medium text-slate-300">{label}</label>
        {hint && <p className="text-xs text-slate-500 mt-0.5">{hint}</p>}
      </div>
      <div className="md:col-span-2">{children}</div>
    </div>
  );
}

export default function SettingsPage() {
  const { user, refreshUser, logout } = useAuth();
  const [saving,  setSaving]  = useState<string | null>(null);
  const [showOld, setShowOld] = useState(false);
  const [showNew, setShowNew] = useState(false);

  // Profile form
  const [profile, setProfile] = useState({ full_name: "", email: "", username: "" });
  // Income form
  const [income, setIncome]  = useState({ monthly_income: "", currency: "INR", savings_goal: "" });
  // Password form
  const [pwForm, setPwForm]  = useState({ current_password: "", new_password: "", confirm: "" });

  useEffect(() => {
    if (user) {
      setProfile({ full_name: user.full_name ?? "", email: user.email, username: user.username });
      setIncome({ monthly_income: String(user.monthly_income), currency: user.currency, savings_goal: String(user.savings_goal) });
    }
  }, [user]);

  const saveProfile = async () => {
    setSaving("profile");
    try {
      await authApi.update({ full_name: profile.full_name || null });
      await refreshUser();
      toast.success("Profile updated");
    } catch { toast.error("Update failed"); }
    finally { setSaving(null); }
  };

  const saveIncome = async () => {
    setSaving("income");
    try {
      await authApi.update({
        monthly_income: parseFloat(income.monthly_income) || 0,
        currency: income.currency,
        savings_goal: parseFloat(income.savings_goal) || 0,
      });
      await refreshUser();
      toast.success("Income settings saved");
    } catch { toast.error("Update failed"); }
    finally { setSaving(null); }
  };

  const savePassword = async () => {
    if (pwForm.new_password !== pwForm.confirm) { toast.error("New passwords don't match"); return; }
    if (pwForm.new_password.length < 8) { toast.error("Password must be at least 8 characters"); return; }
    setSaving("password");
    try {
      await authApi.changePassword({ current_password: pwForm.current_password, new_password: pwForm.new_password });
      setPwForm({ current_password: "", new_password: "", confirm: "" });
      toast.success("Password changed successfully");
    } catch (err: any) {
      toast.error(err?.response?.data?.detail ?? "Failed to change password");
    } finally { setSaving(null); }
  };

  const deactivate = async () => {
    if (!confirm("Are you sure you want to deactivate your account? This action cannot be undone.")) return;
    setSaving("deactivate");
    try {
      await authApi.deactivate();
      toast.success("Account deactivated");
      logout();
    } catch { toast.error("Deactivation failed"); }
    finally { setSaving(null); }
  };

  return (
    <DashboardLayout>
      <SectionHeader title="Settings" subtitle="Manage your account preferences" className="mb-6" />

      {/* ── Profile ───────────────────────────────────────────────────────── */}
      <Section title="Profile" icon={<User size={16} />}>
        {/* Avatar */}
        <div className="flex items-center gap-4 mb-6 pb-6 border-b border-surface-border">
          <div className="w-16 h-16 rounded-2xl bg-brand-500/20 border-2 border-brand-500/30 flex items-center justify-center text-2xl font-bold text-brand-400">
            {user ? getInitials(user.full_name || user.username) : "?"}
          </div>
          <div>
            <p className="text-sm font-medium text-slate-200">{user?.full_name || user?.username}</p>
            <p className="text-xs text-slate-500">{user?.email}</p>
            <p className="text-2xs text-slate-600 mt-1">Member since {user?.created_at ? new Date(user.created_at).getFullYear() : "—"}</p>
          </div>
        </div>

        <Field label="Full name" hint="Displayed in the dashboard header">
          <input className="input-base" value={profile.full_name}
            onChange={e => setProfile(p => ({ ...p, full_name: e.target.value }))}
            placeholder="Jane Smith" />
        </Field>
        <Field label="Email" hint="Cannot be changed">
          <input className="input-base opacity-50 cursor-not-allowed" value={profile.email} readOnly />
        </Field>
        <Field label="Username" hint="Cannot be changed">
          <input className="input-base opacity-50 cursor-not-allowed" value={profile.username} readOnly />
        </Field>

        <div className="flex justify-end mt-4">
          <button onClick={saveProfile} disabled={!!saving} className="btn-primary btn-sm">
            {saving === "profile" ? <Spinner size={14} /> : <Save size={13} />}
            Save profile
          </button>
        </div>
      </Section>

      {/* ── Financial settings ────────────────────────────────────────────── */}
      <Section title="Financial Settings" icon={<Shield size={16} />}>
        <Field label="Monthly income" hint="Used for health score and savings rate">
          <div className="flex gap-2">
            <span className="flex items-center justify-center px-3 bg-surface-hover border border-surface-border rounded-lg text-sm text-slate-400 shrink-0">₹</span>
            <input type="number" className="input-base" value={income.monthly_income}
              onChange={e => setIncome(p => ({ ...p, monthly_income: e.target.value }))}
              placeholder="85000" min={0} />
          </div>
        </Field>
        <Field label="Savings goal" hint="Target monthly savings amount">
          <div className="flex gap-2">
            <span className="flex items-center justify-center px-3 bg-surface-hover border border-surface-border rounded-lg text-sm text-slate-400 shrink-0">₹</span>
            <input type="number" className="input-base" value={income.savings_goal}
              onChange={e => setIncome(p => ({ ...p, savings_goal: e.target.value }))}
              placeholder="17000" min={0} />
          </div>
        </Field>
        <Field label="Currency" hint="Default display currency">
          <select className="input-base" value={income.currency}
            onChange={e => setIncome(p => ({ ...p, currency: e.target.value }))}>
            <option value="INR">INR — Indian Rupee</option>
            <option value="USD">USD — US Dollar</option>
            <option value="EUR">EUR — Euro</option>
            <option value="GBP">GBP — British Pound</option>
          </select>
        </Field>

        <div className="flex justify-end mt-4">
          <button onClick={saveIncome} disabled={!!saving} className="btn-primary btn-sm">
            {saving === "income" ? <Spinner size={14} /> : <Save size={13} />}
            Save settings
          </button>
        </div>
      </Section>

      {/* ── Security ─────────────────────────────────────────────────────── */}
      <Section title="Security" icon={<Lock size={16} />}>
        <Field label="Current password">
          <div className="relative">
            <input type={showOld ? "text" : "password"} className="input-base pr-10"
              value={pwForm.current_password}
              onChange={e => setPwForm(p => ({ ...p, current_password: e.target.value }))}
              placeholder="Your current password" autoComplete="current-password" />
            <button type="button" onClick={() => setShowOld(p => !p)}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300">
              {showOld ? <EyeOff size={14} /> : <Eye size={14} />}
            </button>
          </div>
        </Field>
        <Field label="New password">
          <div className="relative">
            <input type={showNew ? "text" : "password"} className="input-base pr-10"
              value={pwForm.new_password}
              onChange={e => setPwForm(p => ({ ...p, new_password: e.target.value }))}
              placeholder="Minimum 8 characters" autoComplete="new-password" />
            <button type="button" onClick={() => setShowNew(p => !p)}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300">
              {showNew ? <EyeOff size={14} /> : <Eye size={14} />}
            </button>
          </div>
        </Field>
        <Field label="Confirm new password">
          <input type="password" className={cn("input-base", pwForm.confirm && pwForm.confirm !== pwForm.new_password && "border-red-500/50")}
            value={pwForm.confirm}
            onChange={e => setPwForm(p => ({ ...p, confirm: e.target.value }))}
            placeholder="Repeat new password" autoComplete="new-password" />
        </Field>

        <div className="flex items-center justify-between mt-4">
          <button onClick={logout} className="btn-ghost btn-sm text-red-400 hover:text-red-300">
            <LogOut size={13} /> Sign out all devices
          </button>
          <button onClick={savePassword} disabled={!!saving || !pwForm.current_password || !pwForm.new_password} className="btn-primary btn-sm">
            {saving === "password" ? <Spinner size={14} /> : <Lock size={13} />}
            Change password
          </button>
        </div>
      </Section>

      {/* ── Danger zone ───────────────────────────────────────────────────── */}
      <Card className="border-red-500/20">
        <div className="flex items-center gap-2.5 mb-5">
          <div className="p-1.5 rounded-lg bg-red-500/10 text-red-400"><Trash2 size={16} /></div>
          <h2 className="font-display font-semibold text-base text-slate-100">Danger Zone</h2>
        </div>
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-sm font-medium text-slate-200">Deactivate account</p>
            <p className="text-xs text-slate-500 mt-0.5">Permanently deactivate your account and delete all data. This cannot be undone.</p>
          </div>
          <button onClick={deactivate} disabled={!!saving} className="btn-danger btn-sm shrink-0">
            {saving === "deactivate" ? <Spinner size={14} /> : <Trash2 size={13} />}
            Deactivate
          </button>
        </div>
      </Card>
    </DashboardLayout>
  );
}
