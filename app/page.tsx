"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getSupabase, onAuthStateChanged, type User } from "../lib/supabase";
import type { SignalType } from "../lib/api/types";
import EmailAuthForm from "./EmailAuthForm";
import LivePlan from "./LivePlan";

function Avatar({ name, email, photoURL }: { name: string | null; email: string | null; photoURL: string | null }) {
  const [broken, setBroken] = useState(false);
  if (photoURL && !broken) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={photoURL}
        alt=""
        referrerPolicy="no-referrer"
        onError={() => setBroken(true)}
        className="h-7 w-7 rounded-full bg-white/10 object-cover"
      />
    );
  }
  return (
    <span className="grid h-7 w-7 place-items-center rounded-full bg-lime-300 text-[12px] font-bold text-black">
      {(name ?? email ?? "H")[0]?.toUpperCase()}
    </span>
  );
}

export default function Home() {
  const router = useRouter();
  const [auth] = useState(() => getSupabase());
  const [user, setUser] = useState<User | null>(null);
  const [signInOpen, setSignInOpen] = useState(false);
  const [navigating, setNavigating] = useState(false);
  // Which kind of grid signal the backend reports, once the live demo has read it.
  const [signalType, setSignalType] = useState<SignalType | null>(null);
  const navTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  function scrollToSection(hash: string) {
    return (e: React.MouseEvent<HTMLAnchorElement>) => {
      e.preventDefault();
      const el = document.querySelector(hash);
      if (!el) return;
      if (navTimer.current) clearTimeout(navTimer.current);
      setNavigating(false);
      // Force reflow so the motion-blur pulse replays on repeat clicks.
      void document.body.offsetHeight;
      setNavigating(true);
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      navTimer.current = setTimeout(() => setNavigating(false), 600);
    };
  }

  useEffect(() => {
    return () => {
      if (navTimer.current) clearTimeout(navTimer.current);
    };
  }, []);

  useEffect(() => {
    if (!auth) return;
    return onAuthStateChanged(auth, (u) => {
      setUser(u);
      if (u) {
        router.push("/dashboard");
      }
    });
  }, [auth, router]);

  useEffect(() => {
    const els = Array.from(document.querySelectorAll(".js-reveal"));
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) {
            e.target.classList.add("in");
            io.unobserve(e.target);
          }
        }
      },
      { threshold: 0.12 }
    );
    els.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (!signInOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSignInOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [signInOpen]);

  function handleSignIn() {
    setSignInOpen(true);
  }

  function handleAccountClick() {
    if (user) router.push("/dashboard");
  }

  return (
    <main className="min-h-screen bg-black text-zinc-100 antialiased selection:bg-lime-300 selection:text-black">
      <div
        aria-hidden
        className="pointer-events-none fixed inset-0"
        style={{
          backgroundImage:
            "linear-gradient(rgba(255,255,255,0.032) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.032) 1px, transparent 1px)",
          backgroundSize: "80px 80px",
          maskImage: "radial-gradient(ellipse 80% 55% at 50% 0%, black 25%, transparent 75%)",
          WebkitMaskImage: "radial-gradient(ellipse 80% 55% at 50% 0%, black 25%, transparent 75%)",
        }}
      />
      <div className={`relative${navigating ? " nav-motion" : ""}`}>
        {/* nav */}
        <header className="mx-auto flex max-w-7xl items-center justify-between px-6 py-6 sm:px-10 lg:px-16">
          <div className="flex items-center gap-2.5">
            <span className="text-[13px] font-semibold uppercase tracking-[0.28em]">Heliotrope</span>
          </div>
          <nav className="hidden items-center gap-8 text-[13px] text-zinc-500 md:flex">
            <Link href="/dashboard/coordinator" className="transition hover:text-white">Feeder coordinator</Link>
            <a href="#how" onClick={scrollToSection("#how")} className="transition hover:text-white">How it works</a>
            <a href="#loads" onClick={scrollToSection("#loads")} className="transition hover:text-white">Loads</a>
            <a href="#status" onClick={scrollToSection("#status")} className="transition hover:text-white">Status</a>
          </nav>
          {user ? (
            <button
              onClick={handleAccountClick}
              title={user.email ?? ""}
              className="flex items-center gap-2.5 rounded-full border border-white/15 py-1 pl-1 pr-4 transition hover:border-white/40"
            >
              <Avatar name={user.displayName} email={user.email} photoURL={user.photoURL} />
              <span className="max-w-28 truncate text-[13px] text-zinc-200">
                {user.displayName?.split(" ")[0] ?? "Account"}
              </span>
            </button>
          ) : (
            <button
              onClick={handleSignIn}
              className="flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-full bg-white px-5 py-2 text-[13px] font-medium text-black transition hover:bg-zinc-200 active:scale-[0.97]"
            >
              Sign in
            </button>
          )}
        </header>

        {/* hero */}
        <section className="mx-auto max-w-7xl px-6 pt-12 text-center sm:px-16 sm:pt-20 lg:px-24">
          <p className="rise font-mono text-[12px] tracking-[0.08em] text-zinc-500" style={{ animationDelay: "0ms" }}>
            <span className="text-zinc-200">heliotrope</span> <span className="text-zinc-600">· n. —</span> <span className="italic">a plant that turns to face the sun</span>
          </p>
          <h1 className="rise mx-auto mt-8 max-w-5xl text-5xl font-semibold leading-[1.06] tracking-[-0.035em] sm:text-7xl" style={{ animationDelay: "120ms" }}>
            Cleaner charging on<br />
            a shared feeder.
          </h1>
          <p className="rise mx-auto mt-8 max-w-xl text-[15px] leading-8 text-zinc-400 sm:text-base sm:leading-8" style={{ animationDelay: "240ms" }}>
            When chargers aim for the same low-carbon window, demand can exceed
            the feeder limit. Heliotrope plans the charges together, accounting
            for available power, deadlines, and how long each bay waits.
          </p>
          <div className="rise mt-12 flex flex-col items-stretch justify-center gap-4 sm:flex-row sm:items-center" style={{ animationDelay: "360ms" }}>
            <Link href="/dashboard/coordinator" className="rounded-full bg-white px-8 py-3.5 text-center text-sm font-medium text-black transition hover:bg-zinc-200 active:scale-[0.98]">
              Open the feeder coordinator
            </Link>
            <a href="#how" onClick={scrollToSection("#how")} className="rounded-full border border-white/15 px-8 py-3.5 text-center text-sm text-zinc-300 transition hover:border-white/40 hover:text-white active:scale-[0.98]">
              How it works →
            </a>
          </div>
        </section>

        <LivePlan onSignalType={setSignalType} />

        {/* how */}
        <section id="how" className="mx-auto max-w-7xl px-6 py-24 sm:px-10 sm:py-32 lg:px-16">
          <div className="reveal js-reveal grid gap-14 md:grid-cols-[1fr_1.4fr] md:gap-24">
            <div>
              <h2 className="text-3xl font-semibold tracking-[-0.02em] sm:text-4xl">Set it.<br />Forget it.</h2>
              <p className="mt-4 text-[15px] leading-7 text-zinc-500">
                No new habits. No cold showers. You state the need, Heliotrope handles the when.
              </p>
            </div>
            <ol className="divide-y divide-white/10 border-y border-white/10">
              {[
                ["You say what's needed", "“Car charged by 7am. Hot water by 6. Laundry tonight.” Plus the power rating on each appliance's label."],
                ["It finds the clean window", "The grid's carbon intensity rises and falls through the day. Heliotrope slides each load into a cleaner stretch that still meets your time."],
                ["It's ready, with the reasons", "Every plan shows why: what moved and how much CO₂ it saves against running everything now. If a needed-by time can't be met, it says so instead of hiding it."],
              ].map(([t, d], i) => (
                <li key={t} className="flex gap-6 py-8">
                  <span className="font-mono text-[12px] text-zinc-600">0{i + 1}</span>
                  <div>
                    <h3 className="text-[15px] font-medium">{t}</h3>
                    <p className="mt-1.5 text-sm leading-6 text-zinc-500">{d}</p>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* loads */}
        <section id="loads" className="border-y border-white/10 bg-[#080808]">
          <div className="mx-auto max-w-7xl px-4 py-20 sm:px-10 sm:py-24 lg:px-16">
            <h2 className="mx-auto max-w-xl text-center text-3xl font-semibold tracking-[-0.02em] sm:text-4xl">
              Made for the loads that matter
            </h2>
            <p className="mx-auto mt-4 max-w-md text-center text-[15px] leading-7 text-zinc-500">
              Each kind of appliance has its own physics. Heliotrope models the constraint, not just a start time.
            </p>
            <ul className="reveal js-reveal mx-auto mt-12 grid max-w-4xl gap-3 sm:grid-cols-2">
              {[
                {
                  title: "EV charging",
                  kind: "Can pause and resume",
                  desc: "Needs a total amount of energy by a deadline. It can stop and start, so it fills the cleaner hours first.",
                  need: "you give: power (kW), energy (kWh), needed-by time",
                },
                {
                  title: "Water heating",
                  kind: "Keeps a temperature",
                  desc: "Heat is stored. The solver heats ahead of time and keeps the water inside a comfort band. The band and the heat-loss numbers are typical estimates, not measurements.",
                  need: "you give: power (kW), needed-by time",
                },
                {
                  title: "Laundry",
                  kind: "Runs in one go",
                  desc: "Once a cycle starts it must finish. The solver picks the cleanest single start that meets your time.",
                  need: "you give: power (kW), cycle length, needed-by time",
                },
                {
                  title: "Pumps and motors",
                  kind: "Can pause and resume",
                  desc: "Fills a tank in pieces. It runs in the cleaner hours and can stop in between.",
                  need: "you give: power (kW), energy (kWh), needed-by time",
                },
              ].map((c) => (
                <li key={c.title} className="rounded-2xl border border-white/10 bg-[#0a0a0a] p-6">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                    <h3 className="text-[15px] font-medium text-zinc-100">{c.title}</h3>
                    <span className="font-mono text-[11px] text-lime-300/90">{c.kind}</span>
                  </div>
                  <p className="mt-2 text-sm leading-6 text-zinc-500">{c.desc}</p>
                  <p className="mt-3 font-mono text-[11px] text-zinc-600">{c.need}</p>
                </li>
              ))}
            </ul>
            <p className="mx-auto mt-8 max-w-lg text-center text-[13px] leading-6 text-zinc-600">
              Several loads sharing one supply are scheduled together under one &ldquo;Max power at once&rdquo; limit, so they never add up past it. Loads that must stay on, like a fridge, are marked &ldquo;Always on&rdquo;: they are counted but never moved.
            </p>
          </div>
        </section>

        {/* status: what is real today */}
        <section id="status" className="mx-auto max-w-7xl px-4 py-20 sm:px-10 sm:py-28 lg:px-16">
          <div className="reveal js-reveal mx-auto max-w-3xl">
            <p className="font-mono text-[11px] uppercase tracking-[0.22em] text-zinc-600">Where it stands</p>
            <h2 className="mt-3 text-3xl font-semibold tracking-[-0.02em] sm:text-4xl">A working prototype, honestly labelled.</h2>
            <div className="mt-8 grid gap-3 sm:grid-cols-2">
              <div className="rounded-2xl border border-lime-300/20 bg-lime-300/[0.03] p-6">
                <p className="font-mono text-[11px] uppercase tracking-[0.18em] text-lime-300/80">Works today</p>
                <ul className="mt-3 space-y-2.5 text-[13px] leading-6 text-zinc-300">
                  <li>Describe a load in plain words; H1 (an AI model) or built-in rules classify it, and each answer says which.</li>
                  <li>An exact solver (OR-Tools CP-SAT) places it with hard deadlines.</li>
                  <li>
                    {signalType === "PROXY"
                      ? "A grid-carbon curve for the next 24 hours, estimated from real solar and wind forecasts."
                      : signalType === "SYNTHETIC"
                        ? "A grid-carbon curve for the next 24 hours. This deployment is serving made-up test data, and the demo above says so."
                        : signalType
                          ? "A grid-carbon curve for the next 24 hours from the configured source, labelled with its type in the demo above."
                          : "A grid-carbon curve for the next 24 hours; the demo above shows which kind of signal this deployment uses."}
                  </li>
                  <li>Track, replan and compare against running everything now.</li>
                </ul>
              </div>
              <div className="rounded-2xl border border-white/10 bg-[#0a0a0a] p-6">
                <p className="font-mono text-[11px] uppercase tracking-[0.18em] text-zinc-500">Not yet</p>
                <ul className="mt-3 space-y-2.5 text-[13px] leading-6 text-zinc-400">
                  <li>Smart-meter or device control: today you confirm when a load actually runs.</li>
                  <li>
                    {signalType === "MARGINAL" || signalType === "AVERAGE"
                      ? "Our own metering: the grid signal comes from a configured data source, not from meters we run."
                      : signalType === "SYNTHETIC"
                        ? "Real grid data: this deployment is on test data, so its CO₂ figures are illustrative only."
                        : "Metered grid data: unless a metered source is configured, the signal is an estimate from weather, and says so."}
                  </li>
                  <li>Field results: there is no pilot data yet, so no savings claim beyond the live solver above.</li>
                </ul>
              </div>
            </div>
          </div>

          <div className="mx-auto mt-20 max-w-xl text-center">
            <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Put your building on the clean part of the day.</h2>
            <p className="mt-3 text-sm leading-6 text-zinc-500">Start with one hostel, one floor, or one home. Every needed-by time is a hard limit, and if one can&apos;t be met you are told.</p>
            <div className="mt-7 flex flex-col items-stretch justify-center gap-3 sm:flex-row sm:items-center">
              {user ? (
                <button onClick={handleAccountClick} className="cursor-pointer rounded-full bg-lime-300 px-8 py-3 text-sm font-medium text-black transition hover:bg-lime-200 active:scale-[0.98]">
                  Open your dashboard
                </button>
              ) : (
                <button onClick={handleSignIn} className="cursor-pointer rounded-full bg-lime-300 px-8 py-3 text-sm font-medium text-black transition hover:bg-lime-200 active:scale-[0.98]">
                  Try it with your loads
                </button>
              )}
              <a href="mailto:stellarieX@proton.me" className="rounded-full border border-white/15 px-8 py-3 text-center text-sm text-zinc-300 transition hover:border-white/40 hover:text-white">
                Talk to us
              </a>
            </div>
          </div>
        </section>

        <footer className="border-t border-white/10">
          <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-2 px-6 py-8 text-[12px] text-zinc-600 sm:flex-row sm:px-10 lg:px-16">
            <span>Heliotrope</span>
            <a href="mailto:stellarieX@proton.me" className="inline-flex min-h-11 items-center transition hover:text-zinc-300">stellarieX@proton.me</a>
            <span>© {new Date().getFullYear()}</span>
          </div>
        </footer>
      </div>
      {signInOpen && !user && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="home-signin-title"
          className="fixed inset-0 z-50 grid place-items-center bg-black/80 px-4 backdrop-blur-sm"
          onClick={(e) => { if (e.target === e.currentTarget) setSignInOpen(false); }}
        >
          <div className="relative w-full max-w-md rounded-3xl border border-white/15 bg-[#080808] p-6 shadow-2xl sm:p-8">
            <button
              type="button"
              aria-label="Close sign in dialog"
              onClick={() => setSignInOpen(false)}
              className="absolute right-4 top-4 grid h-9 w-9 cursor-pointer place-items-center rounded-full text-zinc-400 transition hover:bg-white/10 hover:text-white"
            >
              ✕
            </button>
            <p className="font-mono text-[11px] uppercase tracking-[0.22em] text-zinc-500">Heliotrope</p>
            <h2 id="home-signin-title" className="mt-2 text-2xl font-semibold tracking-tight text-white">
              Sign in to continue
            </h2>
            <p className="mt-1 text-sm text-zinc-500">Use your email and password, or create an account.</p>
            <EmailAuthForm auth={auth} destination="dashboard" onSuccess={() => setSignInOpen(false)} />
          </div>
        </div>
      )}
    </main>
  );
}
