"use client";

import { useState, type FormEvent } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import { signInWithPassword, signUpWithPassword } from "../lib/supabase";

type Mode = "signin" | "signup";

export default function EmailAuthForm({
  auth,
  destination = "dashboard",
  onSuccess,
  initialMode = "signin",
}: {
  auth: SupabaseClient | null;
  destination?: "dashboard" | "account" | "coordinator";
  onSuccess?: () => void;
  initialMode?: Mode;
}) {
  const [mode, setMode] = useState<Mode>(initialMode);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!auth) {
      setError("Sign-in isn't configured on this deployment (the Supabase keys are missing).");
      return;
    }
    const cleanEmail = email.trim();
    if (!cleanEmail) {
      setError("Enter your email address.");
      return;
    }
    if (password.length < 6) {
      setError("Password must be at least 6 characters.");
      return;
    }

    setBusy(true);
    try {
      if (mode === "signin") {
        await signInWithPassword(auth, cleanEmail, password);
        onSuccess?.();
      } else {
        const res = await signUpWithPassword(auth, cleanEmail, password, destination);
        if (res.needsConfirmation) {
          setNotice("Account created. Check your email for a confirmation link, then sign in.");
          setMode("signin");
          setPassword("");
        } else {
          onSuccess?.();
        }
      }
    } catch (err) {
      const message = err instanceof Error && err.message ? err.message : "Authentication failed. Try again.";
      setError(message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="mt-6 w-full max-w-sm text-left">
      <div className="grid grid-cols-2 rounded-full border border-white/10 bg-[#080808] p-1 text-[13px]">
        <button
          type="button"
          onClick={() => { setMode("signin"); setError(null); setNotice(null); }}
          aria-pressed={mode === "signin"}
          className={`min-h-9 cursor-pointer rounded-full px-3 font-medium transition ${mode === "signin" ? "bg-white text-black" : "text-zinc-400 hover:text-white"}`}
        >
          Sign in
        </button>
        <button
          type="button"
          onClick={() => { setMode("signup"); setError(null); setNotice(null); }}
          aria-pressed={mode === "signup"}
          className={`min-h-9 cursor-pointer rounded-full px-3 font-medium transition ${mode === "signup" ? "bg-white text-black" : "text-zinc-400 hover:text-white"}`}
        >
          Create account
        </button>
      </div>

      <label htmlFor={`auth-email-${destination}`} className="mt-5 block text-[13px] text-zinc-400">
        Email
      </label>
      <input
        id={`auth-email-${destination}`}
        type="email"
        required
        autoComplete="email"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        placeholder="you@example.com"
        disabled={busy || !auth}
        className="mt-1.5 w-full rounded-xl border border-white/10 bg-[#0a0a0a] px-4 py-2.5 text-sm text-white placeholder:text-zinc-600 focus:border-white/30 focus:outline-none disabled:opacity-60"
      />

      <label htmlFor={`auth-password-${destination}`} className="mt-4 block text-[13px] text-zinc-400">
        Password
      </label>
      <input
        id={`auth-password-${destination}`}
        type="password"
        required
        minLength={6}
        autoComplete={mode === "signin" ? "current-password" : "new-password"}
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        placeholder="At least 6 characters"
        disabled={busy || !auth}
        className="mt-1.5 w-full rounded-xl border border-white/10 bg-[#0a0a0a] px-4 py-2.5 text-sm text-white placeholder:text-zinc-600 focus:border-white/30 focus:outline-none disabled:opacity-60"
      />

      <button
        type="submit"
        disabled={busy || !auth}
        className="mt-6 flex w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-white px-7 py-2.5 text-sm font-medium text-black transition hover:bg-zinc-200 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-60"
      >
        {busy && <span className="spinner" />}
        {busy ? (mode === "signin" ? "Signing in…" : "Creating account…") : (mode === "signin" ? "Sign in" : "Create account")}
      </button>

      {error && (
        <p role="alert" className="mt-3 font-mono text-[12px] text-orange-300">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="mt-3 font-mono text-[12px] text-lime-300">
          {notice}
        </p>
      )}
    </form>
  );
}
