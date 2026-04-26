/**
 * pages/signup.tsx — Account creation page.
 */
import React, { useState } from "react";
import { useRouter } from "next/router";
import Link from "next/link";
import toast from "react-hot-toast";
import { useAuth } from "@/context/AuthContext";
import { Zap, Eye, EyeOff, ArrowRight, Check } from "lucide-react";
import { Spinner } from "@/components/ui";
import { cn, isValidEmail } from "@/lib/utils";

interface FormState {
  email: string;
  username: string;
  password: string;
  confirm: string;
  full_name: string;
  monthly_income: string;
}

const PASS_CHECKS = [
  { label: "At least 8 characters",  test: (p: string) => p.length >= 8 },
  { label: "One uppercase letter",    test: (p: string) => /[A-Z]/.test(p) },
  { label: "One number",              test: (p: string) => /\d/.test(p) },
];

export default function SignupPage() {
  const { login } = useAuth();
  const router    = useRouter();

  const [form,    setForm]    = useState<FormState>({ email: "", username: "", password: "", confirm: "", full_name: "", monthly_income: "" });
  const [showPw,  setShowPw]  = useState(false);
  const [loading, setLoading] = useState(false);
  const [step,    setStep]    = useState<1 | 2>(1);

  const set = (key: keyof FormState) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm(f => ({ ...f, [key]: e.target.value }));

  const validateStep1 = () => {
    if (!isValidEmail(form.email)) { toast.error("Enter a valid email address"); return false; }
    if (form.username.length < 3)  { toast.error("Username must be at least 3 characters"); return false; }
    if (!PASS_CHECKS.every(c => c.test(form.password))) { toast.error("Password doesn't meet requirements"); return false; }
    if (form.password !== form.confirm) { toast.error("Passwords don't match"); return false; }
    return true;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (step === 1) { if (validateStep1()) setStep(2); return; }

    setLoading(true);
    try {
      const { authApi } = await import("@/lib/api");
      await authApi.signup({
        email:          form.email,
        username:       form.username,
        password:       form.password,
        full_name:      form.full_name || undefined,
        monthly_income: form.monthly_income ? parseFloat(form.monthly_income) : 0,
        currency:       "INR",
      });
      await login(form.email, form.password);
      router.push("/dashboard");
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Signup failed. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-surface page-grid flex items-center justify-center p-4">
      <div className="w-full max-w-sm animate-fade-in">
        {/* Logo */}
        <div className="flex flex-col items-center mb-8">
          <div className="w-12 h-12 rounded-2xl bg-brand-gradient flex items-center justify-center shadow-glow-brand mb-4">
            <Zap size={22} className="text-white" />
          </div>
          <h1 className="font-display font-bold text-2xl text-slate-100">Create account</h1>
          <p className="text-slate-500 text-sm mt-1">
            {step === 1 ? "Step 1 of 2 — Your credentials" : "Step 2 of 2 — Optional details"}
          </p>
        </div>

        {/* Step indicator */}
        <div className="flex items-center gap-2 mb-6">
          {[1, 2].map(s => (
            <div key={s} className={cn("h-1 flex-1 rounded-full transition-all duration-300",
              s <= step ? "bg-brand-500" : "bg-surface-border")} />
          ))}
        </div>

        <form onSubmit={handleSubmit} className="card p-6 space-y-4">
          {step === 1 ? (
            <>
              <div>
                <label className="label">Email address</label>
                <input type="email" required value={form.email} onChange={set("email")}
                  className="input-base" placeholder="you@example.com" autoComplete="email" />
              </div>
              <div>
                <label className="label">Username</label>
                <input type="text" required value={form.username} onChange={set("username")}
                  className="input-base" placeholder="yourname" minLength={3} maxLength={50}
                  autoComplete="username" />
              </div>
              <div>
                <label className="label">Password</label>
                <div className="relative">
                  <input type={showPw ? "text" : "password"} required value={form.password}
                    onChange={set("password")} className="input-base pr-10"
                    placeholder="Create a strong password" autoComplete="new-password" />
                  <button type="button" onClick={() => setShowPw(p => !p)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300">
                    {showPw ? <EyeOff size={15} /> : <Eye size={15} />}
                  </button>
                </div>
                {/* Password strength */}
                {form.password && (
                  <div className="mt-2 space-y-1">
                    {PASS_CHECKS.map(c => (
                      <div key={c.label} className={cn("flex items-center gap-2 text-2xs transition-colors", c.test(form.password) ? "text-brand-400" : "text-slate-500")}>
                        <Check size={10} className={cn(c.test(form.password) ? "opacity-100" : "opacity-30")} />
                        {c.label}
                      </div>
                    ))}
                  </div>
                )}
              </div>
              <div>
                <label className="label">Confirm password</label>
                <input type="password" required value={form.confirm} onChange={set("confirm")}
                  className={cn("input-base", form.confirm && form.confirm !== form.password && "border-red-500/50 focus:ring-red-500/30")}
                  placeholder="Repeat your password" autoComplete="new-password" />
                {form.confirm && form.confirm !== form.password && (
                  <p className="text-2xs text-red-400 mt-1">Passwords don't match</p>
                )}
              </div>
            </>
          ) : (
            <>
              <div className="p-3 rounded-lg bg-brand-500/5 border border-brand-500/15 text-xs text-brand-400">
                ✓ Account set up for <strong>{form.email}</strong>. These details help personalise your insights.
              </div>
              <div>
                <label className="label">Full name <span className="text-slate-600 normal-case font-normal">optional</span></label>
                <input type="text" value={form.full_name} onChange={set("full_name")}
                  className="input-base" placeholder="Jane Smith" autoComplete="name" />
              </div>
              <div>
                <label className="label">Monthly income (₹) <span className="text-slate-600 normal-case font-normal">optional</span></label>
                <input type="number" value={form.monthly_income} onChange={set("monthly_income")}
                  className="input-base" placeholder="85000" min={0} step={1000} />
                <p className="text-2xs text-slate-500 mt-1">Used to calculate your savings rate and health score.</p>
              </div>
            </>
          )}

          <button type="submit" disabled={loading} className="btn-primary w-full mt-2">
            {loading ? <Spinner size={16} /> : step === 1 ? <>Next <ArrowRight size={15} /></> : <>Create account <ArrowRight size={15} /></>}
          </button>

          {step === 2 && (
            <button type="button" onClick={() => setStep(1)} className="btn-ghost w-full text-xs">← Back</button>
          )}
        </form>

        <p className="text-center text-sm text-slate-500 mt-4">
          Already have an account?{" "}
          <Link href="/login" className="text-brand-400 hover:text-brand-300 transition-colors">Sign in</Link>
        </p>
      </div>
    </div>
  );
}
