"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import type { EmailOtpType } from "@supabase/supabase-js";
import { getSupabase } from "../../../lib/supabase";

export default function AuthCallback() {
  const [error, setError] = useState("");
  useEffect(() => {
    const client = getSupabase();
    if (!client) { queueMicrotask(() => setError("Sign-in is not configured.")); return; }
    const parameters = new URLSearchParams(window.location.search);
    if (parameters.has("error") || parameters.has("error_code")) {
      queueMicrotask(() => setError("Sign-in could not be completed. Please try again."));
      return;
    }
    let cancelled = false;
    const tokenHash = parameters.get("token_hash");
    const type = parameters.get("type") as EmailOtpType | null;
    const finish = async () => {
      if (tokenHash && type) {
        const { error: otpError } = await client.auth.verifyOtp({ token_hash: tokenHash, type });
        if (cancelled) return;
        if (otpError) {
          setError("Confirmation link expired or invalid. Please sign in again.");
          return;
        }
      }
      const { data, error: authError } = await client.auth.getSession();
      if (cancelled) return;
      if (authError || !data.session) {
        setError("Sign-in could not be completed. Please try again.");
        return;
      }
      const next = parameters.get("next");
      window.location.replace(
        next === "account"
          ? "/account"
          : next === "coordinator"
            ? "/dashboard/coordinator"
            : "/dashboard",
      );
    };
    void finish();
    return () => { cancelled = true; };
  }, []);
  return <main className="grid min-h-screen place-items-center bg-black text-zinc-300">{error ? <p role="alert">{error} <Link href="/" className="underline">Return home</Link></p> : <p>Completing sign-in…</p>}</main>;
}
