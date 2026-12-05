"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import EmailAuthForm from "../../EmailAuthForm";
import { getFeederReplay } from "@/lib/api/client";
import type {
  CoordinationResult,
  EarlyDeparture,
  FeederGridSource,
  FeederObjective,
  FeederReplay as Replay,
  FeederScenario,
  ReadinessFrontier,
} from "@/lib/api/types";
import { getSupabase, onAuthStateChanged, signOut, type User } from "../../../lib/supabase";
import styles from "./feeder.module.css";

type Fairness = "AVG" | "MAX";

type ReplaySelection = {
  scenario: FeederScenario;
  objective: FeederObjective;
  fairness: Fairness;
  disruption: boolean;
  guarantee: boolean;
  source: FeederGridSource;
};

function readSelection(query: string): ReplaySelection {
  const params = new URLSearchParams(query);
  const scenario = params.get("scenario");
  const objective = params.get("objective");
  const source = params.get("source");
  return {
    scenario: scenario === "short-deadline" || scenario === "campus-microgrid" ? scenario : "shared-feeder",
    objective: objective === "balanced" || objective === "cost" ? objective : "carbon",
    fairness: params.get("fairness") === "AVG" ? "AVG" : "MAX",
    disruption: scenario !== "campus-microgrid" && params.get("disruption") === "true",
    guarantee: scenario !== "short-deadline" && params.get("guarantee") === "true",
    source: source === "audited" || source === "india" ? source : "live",
  };
}

const sourceLabels: Record<FeederGridSource, string> = {
  live: "Live NESO",
  audited: "Audited Dec 1",
  india: "India Western Grid (IN-WE)",
};

const objectiveLabels: Record<FeederObjective, string> = {
  carbon: "Minimize CO₂",
  balanced: "Balanced",
  cost: "Minimize MPERC ₹",
};

function clock(value: string | null) {
  return value ? new Date(value).toISOString().slice(11, 16) : "—";
}

function utcStamp(value: string | null) {
  if (!value) return "—";
  const iso = new Date(value).toISOString();
  return `${iso.slice(0, 10)} ${iso.slice(11, 16)} UTC`;
}

function clockIst(value: string | null) {
  if (!value) return "—";
  const istMs = new Date(value).getTime() + 330 * 60_000;
  return new Date(istMs).toISOString().slice(11, 16);
}

function bay(id: string) {
  return id
    .replace(/-floor$/, " (Hr 2 floor)")
    .replace(/-flex$/, " (Flex)")
    .replace(/^bay-/, "Bay ");
}

function fixed(value: number | null | undefined, places = 1) {
  return value === null || value === undefined ? "—" : value.toFixed(places);
}

function inr(value: number | null | undefined) {
  return value === null || value === undefined ? "—" : `₹${value.toFixed(2)}`;
}

function signedKg(delta: number) {
  const clean = Math.abs(delta) < 0.0005 ? 0 : delta;
  if (clean === 0) return "0.000 kg";
  return `${clean > 0 ? "+" : "-"}${Math.abs(clean).toFixed(3)} kg`;
}

function signedInr(delta: number) {
  const clean = Math.abs(delta) < 0.005 ? 0 : delta;
  if (clean === 0) return "₹0.00";
  return `${clean > 0 ? "+" : "-"}₹${Math.abs(clean).toFixed(2)}`;
}

function carbonTypeLabel({ type, zone }: Replay["carbon"]) {
  if (type === "LIVE") return "Live";
  if (type === "AUDITED") return zone === "IN-WE" ? "Audited history" : "Audited Dec 1 actuals";
  return "Cached real snapshot";
}

const departurePlans = {
  asap: { label: "Centralized ASAP", color: styles.asap },
  coordinated: { label: "Pure CP-SAT", color: styles.coordinated },
  guaranteed: { label: "Minimum-charge guarantee CP-SAT", color: styles.revised },
};

function elapsed(minutes: number) {
  if (minutes < 60) return `${minutes} min`;
  const remainder = minutes % 60;
  return `${Math.floor(minutes / 60)} h${remainder ? ` ${remainder} min` : ""}`;
}

function independentCheckpointStats(
  independent: CoordinationResult,
  checkpointIso: string,
  minimumKwh: number,
): { minKwh: number; stranded: number } {
  const cutoff = new Date(checkpointIso).getTime();
  const byBay = new Map<string, number>();
  for (const part of independent.participants) {
    byBay.set(part.participant_id, 0);
  }
  for (const job of independent.jobs) {
    const start = new Date(job.scheduled_start).getTime();
    const end = new Date(job.scheduled_end).getTime();
    if (end <= start) continue;
    const overlap = Math.max(0, Math.min(end, cutoff) - start);
    const kwh = job.energy_kwh * (overlap / (end - start));
    byBay.set(job.participant_id, (byBay.get(job.participant_id) ?? 0) + kwh);
  }
  const values = Array.from(byBay.values());
  if (!values.length) return { minKwh: 0, stranded: 0 };
  return {
    minKwh: Math.min(...values),
    stranded: values.filter((v) => v + 1e-6 < minimumKwh).length,
  };
}

function DepartureComparison({ departure, slotMinutes, slotCount, targetKwh }: {
  departure: EarlyDeparture; slotMinutes: number; slotCount: number; targetKwh: number;
}) {
  const [selectedBay, setBay] = useState(departure.bays[0] ?? "bay-1");
  const defaultSlot = departure.checkpoint_minutes / slotMinutes;
  const [leaveSlot, setLeaveSlot] = useState(defaultSlot);
  const leaveTime = elapsed(leaveSlot * slotMinutes);
  const readinessCost = departure.carbon_cost_of_readiness_kg ?? departure.guarantee_extra_co2_kg;
  const co2Saved = departure.co2_saved_vs_asap_kg;
  const costSaved = departure.cost_saved_vs_asap_inr;

  return (
    <section className={styles.departure} aria-labelledby="departure-title">
      <div>
        <h2 id="departure-title">Unplug a bay at {leaveTime}</h2>
        <p className={styles.panelDesc}>
          Every bay needs {targetKwh} kWh total, with a {departure.minimum_kwh} kWh readiness floor by{" "}
          {elapsed(departure.checkpoint_minutes)} so no driver is stranded if they unplug early.
        </p>
        <div className={styles.departureControls}>
          <div className={styles.baySelector}>
            <span id="unplug-bay-label">Charging bay</span>
            <div className={styles.bayButtons} role="group" aria-labelledby="unplug-bay-label">
              {departure.bays.map((id) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={selectedBay === id}
                  onClick={() => setBay(id)}
                >
                  {bay(id)}
                </button>
              ))}
            </div>
          </div>
          <label className={styles.unplug}>Unplug after <strong>{leaveTime}</strong>
            <input
              type="range"
              min={0}
              max={slotCount}
              step={1}
              value={leaveSlot}
              aria-valuetext={leaveTime}
              onChange={(event) => setLeaveSlot(event.target.valueAsNumber)}
            />
          </label>
        </div>
      </div>
      <div className={styles.tableScroll}>
        <table aria-label={`Charging comparison for ${bay(selectedBay)} after ${leaveTime}`}>
          <thead>
            <tr>
              <th scope="col">Schedule</th>
              <th scope="col">Charge at {leaveTime}</th>
              <th scope="col">Readiness status</th>
              <th scope="col">Plan CO₂</th>
              <th scope="col">Plan cost (INR)</th>
            </tr>
          </thead>
          <tbody>
            {departure.plans.map((plan) => {
              const { label, color } = departurePlans[plan.id];
              const charge = plan.charged_kwh_by_bay[selectedBay]?.[leaveSlot];
              const ready = charge !== undefined && charge + 1e-6 >= departure.minimum_kwh;
              return (
                <tr key={plan.id}>
                  <th scope="row">{label}</th>
                  <td>
                    {charge === undefined ? "Unavailable" : <>
                      <strong>{charge} kWh</strong>
                      <div className={styles.chargeTrack} aria-hidden="true">
                        <span className={color} style={{ width: `${100 * charge / targetKwh}%` }} />
                      </div>
                    </>}
                  </td>
                  <td className={ready ? styles.readyText : styles.strandedText}>
                    {charge === undefined
                      ? "—"
                      : ready
                        ? `Ready (≥ ${departure.minimum_kwh} kWh)`
                        : `Stranded (< ${departure.minimum_kwh} kWh)`}
                  </td>
                  <td>{plan.co2_kg === null ? "—" : `${fixed(plan.co2_kg, 3)} kg`}</td>
                  <td>{inr(plan.cost_inr)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className={styles.guaranteeCost}>
        {readinessCost !== null && <>
          Carbon cost of readiness: <strong>{signedKg(readinessCost)} CO₂</strong> vs. the pausable carbon-only reference
        </>}
        {co2Saved !== null && costSaved !== null && <>
          {" · "}
          {co2Saved >= 0 ? <>Saves <strong>{fixed(co2Saved, 3)} kg CO₂</strong></> : <>Adds <strong>{fixed(Math.abs(co2Saved), 3)} kg CO₂</strong></>}
          {" and "}
          {costSaved >= 0 ? <>saves <strong>{inr(costSaved)}</strong></> : <>adds <strong>{inr(Math.abs(costSaved))}</strong></>}
          {" vs. centralized ASAP"}
        </>}
        .
      </p>
    </section>
  );
}

function SectionDivider({ label }: { label: string }) {
  return (
    <div className={styles.sectionDivider}>
      <span>{label}</span>
    </div>
  );
}

function FrontierPanel({ frontier }: { frontier: ReadinessFrontier }) {
  const scale = Math.max(1, ...frontier.points.map((point) => point.co2_kg ?? 0));
  return (
    <section className={styles.frontier} aria-labelledby="frontier-title">
      <h2 id="frontier-title">Readiness-Carbon Pareto Frontier</h2>
      <p className={styles.panelDesc}>Charging CO₂ at each per-bay Hour 2 floor, solved in 15-minute slots.</p>
      <div className={styles.frontierBars} aria-hidden="true">
        {frontier.points.map((point) => (
          <div key={point.min_kwh_by_hr2}>
            <span className={styles.frontierTrack}>
              {point.co2_kg === null
                ? <i className={styles.frontierUnavailable}>×</i>
                : <i className={point.min_kwh_by_hr2 === frontier.max_feasible_kwh ? styles.frontierKnee : undefined}
                    style={{ height: `${point.co2_kg / scale * 100}%` }} />}
            </span>
            {point.min_kwh_by_hr2} kWh
          </div>
        ))}
      </div>
      <div className={styles.tableScroll}>
        <table aria-label="Hour 2 readiness floors">
          <thead><tr>
            <th scope="col">Floor</th><th scope="col">Solver status</th><th scope="col">CO₂ (kg)</th>
            <th scope="col">Cost</th><th scope="col" className={styles.frontierDetail}>Stranded bays</th>
            <th scope="col" className={styles.frontierDetail}>Δ CO₂ (kg)</th>
            <th scope="col" className={styles.frontierDetail}>Δ gCO₂/kWh of floor</th>
          </tr></thead>
          <tbody>{frontier.points.map((point) => (
            <tr key={point.min_kwh_by_hr2}>
              <th scope="row">{point.min_kwh_by_hr2} kWh</th>
              <td className={point.status === "INFEASIBLE" ? styles.strandedText : styles.readyText}>
                {point.status === "INFEASIBLE" ? "PROVEN INFEASIBLE" : point.status}
                {point.min_kwh_by_hr2 === frontier.max_feasible_kwh && " · feasible knee"}
              </td>
              <td>{fixed(point.co2_kg, 3)}</td><td>{inr(point.cost_inr)}</td>
              <td className={styles.frontierDetail}>{point.stranded_bays_at_hr2 ?? "—"}</td>
              <td className={styles.frontierDetail}>{fixed(point.extra_co2_vs_zero_kg, 3)}</td>
              <td className={styles.frontierDetail}>{fixed(point.marginal_gco2_per_kwh_floor)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className={styles.frontierNote}>
        <strong>{frontier.discrete_cliff_kwh} kWh discrete packing cliff.</strong>{" "}
        {frontier.discrete_usable_kwh_hr2} kWh discrete vs. {frontier.continuous_headroom_kwh_hr2} kWh continuous. {frontier.packing_note}
      </p>
    </section>
  );
}

function ComparisonMatrix({ replay }: { replay: Replay }) {
  const { comparison, early_departure: departure, slots, slot_minutes: slotMin, capacity_kw: cap } = replay;
  if (!departure || !comparison.guaranteed) return null;

  const checkpointSlot = departure.checkpoint_minutes / slotMin;
  const checkpointIso = slots[checkpointSlot]?.timestamp ?? replay.deadline;
  const indepReadiness = independentCheckpointStats(comparison.independent, checkpointIso, departure.minimum_kwh);
  const byPlan = new Map(departure.plans.map((p) => [p.id, p]));
  const asapPlan = byPlan.get("asap");
  const coordPlan = byPlan.get("coordinated");
  const guarPlan = byPlan.get("guaranteed");
  const asapPeak = comparison.asap.profile_kw.length ? Math.max(...comparison.asap.profile_kw) : null;

  const rows = [
    {
      name: "Independent carbon-greedy",
      peak: comparison.independent.metrics.peak_kw,
      overloadMin: comparison.independent.metrics.capacity_violations * slotMin,
      minHr2: indepReadiness.minKwh,
      stranded: indepReadiness.stranded,
      co2: comparison.independent.metrics.total_co2_kg,
      cost: comparison.costs_inr.independent,
    },
    {
      name: "Centralized ASAP",
      peak: asapPeak,
      overloadMin: 0,
      minHr2: asapPlan?.min_kwh_at_checkpoint ?? null,
      stranded: asapPlan?.stranded_bays_at_checkpoint ?? null,
      co2: comparison.asap.co2_kg,
      cost: comparison.costs_inr.asap,
    },
    {
      name: `Pure CP-SAT (${objectiveLabels[replay.objective]})`,
      peak: comparison.coordinated.metrics.peak_kw,
      overloadMin: comparison.coordinated.metrics.capacity_violations * slotMin,
      minHr2: coordPlan?.min_kwh_at_checkpoint ?? null,
      stranded: coordPlan?.stranded_bays_at_checkpoint ?? null,
      co2: comparison.coordinated.metrics.total_co2_kg,
      cost: comparison.costs_inr.coordinated,
    },
    {
      name: "Minimum-charge guarantee CP-SAT",
      peak: comparison.guaranteed.metrics.peak_kw,
      overloadMin: comparison.guaranteed.metrics.capacity_violations * slotMin,
      minHr2: guarPlan?.min_kwh_at_checkpoint ?? null,
      stranded: guarPlan?.stranded_bays_at_checkpoint ?? null,
      co2: comparison.guaranteed.metrics.total_co2_kg,
      cost: comparison.costs_inr.guaranteed,
    },
  ];

  return (
    <section className={styles.matrix} aria-labelledby="matrix-title">
      <div className={styles.plotHeader}>
        <div>
          <h2 id="matrix-title">Four-strategy feeder summary</h2>
          <p className={styles.panelDesc}>
            48 kWh EV charging across 6 bays on a {cap} kW feeder ({replay.baseline_kw} kW background excluded from CO₂ and ₹ totals).
          </p>
        </div>
      </div>
      <div className={styles.tableScroll}>
        <table>
          <thead>
            <tr>
              <th scope="col">Strategy</th>
              <th scope="col">Peak kW</th>
              <th scope="col">Overload</th>
              <th scope="col">Min @ Hr 2</th>
              <th scope="col">Stranded @ Hr 2</th>
              <th scope="col">Est. CO₂</th>
              <th scope="col">Est. Cost (INR)</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.name}>
                <th scope="row">{row.name}</th>
                <td>{row.peak === null ? "—" : `${fixed(row.peak, 0)} kW`}</td>
                <td className={row.overloadMin > 0 ? styles.strandedText : undefined}>{row.overloadMin} min</td>
                <td>{row.minHr2 === null ? "—" : `${fixed(row.minHr2, 1)} kWh`}</td>
                <td className={row.stranded === 0 ? styles.readyText : row.stranded ? styles.strandedText : undefined}>
                  {row.stranded === null ? "—" : `${row.stranded} / ${departure.bays.length}`}
                </td>
                <td>{row.co2 === null ? "—" : `${fixed(row.co2, 3)} kg`}</td>
                <td>{inr(row.cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className={styles.provenanceNote}>
        Carbon source: <strong>{carbonTypeLabel(replay.carbon)}</strong> · {replay.carbon.label}
        {replay.carbon.fetched_at ? ` · captured ${utcStamp(replay.carbon.fetched_at)}` : ""}
        {replay.carbon.url ? <> (<a href={replay.carbon.url}>{replay.carbon.zone === "IN-WE" ? "Electricity Maps" : "NESO feed"}</a>)</> : null}
        {" · "}
        Tariff reference: <strong>{replay.tariff.label}</strong> ({clockIst(slots[0]?.timestamp)}–{clockIst(replay.deadline)} IST: Night {inr(replay.tariff.bands.night.rate_inr_per_kwh)}/kWh, Peak {inr(replay.tariff.bands.peak.rate_inr_per_kwh)}/kWh, Solar {inr(replay.tariff.bands.solar.rate_inr_per_kwh)}/kWh).
      </p>
    </section>
  );
}

function FeederChart({ replay, activeCoordinated, activeLabel, usingGuarantee }: {
  replay: Replay;
  activeCoordinated: CoordinationResult;
  activeLabel: string;
  usingGuarantee: boolean;
}) {
  const { comparison, recovery, slots, capacity_kw: cap } = replay;
  const independent = comparison.independent.aggregate_profile.map((point) => point.total_kw);
  const coordinated = activeCoordinated.aggregate_profile.map((point) => point.total_kw);
  const guaranteed = comparison.guaranteed?.aggregate_profile.map((point) => point.total_kw) ?? [];
  const pureCoord = comparison.coordinated.aggregate_profile.map((point) => point.total_kw);
  const asap = comparison.asap.profile_kw;
  const revised = recovery && "profile_kw" in recovery ? recovery.profile_kw : [];
  const peak = Math.ceil(Math.max(cap, ...independent, ...coordinated, ...asap, ...revised) / 10) * 10;
  const hasPlan = coordinated.length > 0;
  const carbonMax = Math.max(1, ...slots.map((slot) => slot.gco2_per_kwh));
  const activeColorClass = usingGuarantee ? styles.revised : styles.coordinated;

  return (
    <section className={styles.plotPanel} aria-labelledby="feeder-chart-title">
      <div className={styles.plotHeader}>
        <h2 id="feeder-chart-title">Feeder demand</h2>
        <ul className={styles.legend}>
          <li><i className={styles.independent} />Independent</li>
          {asap.length > 0 && <li><i className={styles.asap} />Centralized ASAP</li>}
          {hasPlan && <li><i className={activeColorClass} />{activeLabel}</li>}
          {revised.length > 0 && <li><i className={styles.replannedBar} />Replanned</li>}
        </ul>
      </div>
      <div className={styles.chart} aria-hidden="true">
        {[0, 10, 20, 30, 40, 50, 60].filter((kw) => kw <= peak && kw !== cap).map((kw) => (
          <div key={kw} className={styles.gridline} style={{ bottom: `${100 * kw / peak}%` }}>
            <span>{kw}</span>
          </div>
        ))}
        <div className={styles.capLine} style={{ bottom: `${100 * cap / peak}%` }}><span>{cap}</span></div>
        <div className={styles.columns}>
          {slots.map((slot, i) => (
            <div key={slot.timestamp} className={styles.column} title={`${clock(slot.timestamp)} UTC (${clockIst(slot.timestamp)} IST) · Independent ${independent[i]} kW${asap.length ? ` · ASAP ${asap[i]} kW` : ""}${hasPlan ? ` · ${activeLabel} ${coordinated[i]} kW` : ""}${revised.length ? ` · Replanned ${revised[i]} kW` : ""}`}>
              <i className={styles.independent} style={{ height: `${100 * independent[i] / peak}%` }}>
                {independent[i] > cap && <b style={{ height: `${100 * (independent[i] - cap) / independent[i]}%` }} />}
              </i>
              {asap.length > 0 && <i className={styles.asap} style={{ height: `${100 * asap[i] / peak}%` }} />}
              {hasPlan && <i className={activeColorClass} style={{ height: `${100 * coordinated[i] / peak}%` }} />}
              {revised.length > 0 && <i className={styles.replannedBar} style={{ height: `${100 * revised[i] / peak}%` }} />}
            </div>
          ))}
        </div>
      </div>
      <div className={styles.times} aria-hidden="true">
        {slots.map((slot, i) => <span key={slot.timestamp}>{i % 2 === 0 ? clock(slot.timestamp) : ""}</span>)}
      </div>
      <div className={styles.plotLabels}><span>Demand in kW</span><span className={styles.limit}>Dashed line marks the {cap} kW limit</span><span>UTC</span></div>
      <div className={styles.carbon}>
        <div className={styles.carbonStrip} aria-hidden="true">
          {slots.map((slot) => <i key={slot.timestamp} title={`${clock(slot.timestamp)} UTC · ${slot.gco2_per_kwh} gCO₂/kWh`} style={{ opacity: 0.2 + 0.8 * slot.gco2_per_kwh / carbonMax }} />)}
        </div>
        <div className={styles.plotLabels}>
          <span>Grid intensity in gCO₂/kWh</span>
          <span>
            {carbonTypeLabel(replay.carbon)} ·{" "}
            {replay.carbon.url ? <a href={replay.carbon.url}>{replay.carbon.label}</a> : replay.carbon.label}
            {replay.carbon.fetched_at ? ` · ${utcStamp(replay.carbon.fetched_at)}` : ""}
          </span>
        </div>
      </div>
      <div className={styles.tariff}>
        <div className={styles.tariffStrip} aria-hidden="true">
          {slots.map((slot) => (
            <i
              key={slot.timestamp}
              className={slot.tariff_band === "solar" ? styles.bandSolar : slot.tariff_band === "peak" ? styles.bandPeak : styles.bandNight}
              title={`${clockIst(slot.timestamp)} IST · ${slot.tariff_band.toUpperCase()} · ₹${slot.tariff_inr_per_kwh.toFixed(2)}/kWh`}
            />
          ))}
        </div>
        <div className={styles.plotLabels}>
          <span>{replay.tariff.label} (IST)</span>
          <span>Solar ₹{replay.tariff.bands.solar.rate_inr_per_kwh.toFixed(2)} · Night ₹{replay.tariff.bands.night.rate_inr_per_kwh.toFixed(2)} · Peak ₹{replay.tariff.bands.peak.rate_inr_per_kwh.toFixed(2)} /kWh</span>
        </div>
      </div>
      <details className={styles.data}>
        <summary>Slot-by-slot data table</summary>
        <div className={styles.tableScroll}>
          <table>
            <caption>Half-hour feeder demand (kW), carbon intensity, and IST ToD rate</caption>
            <thead>
              <tr>
                <th scope="col">UTC</th>
                <th scope="col">IST</th>
                <th scope="col">gCO₂/kWh</th>
                <th scope="col">ToD ₹/kWh</th>
                <th scope="col">Indep.</th>
                <th scope="col">ASAP</th>
                <th scope="col">Pure CP-SAT</th>
                {guaranteed.length > 0 && <th scope="col">Guarantee</th>}
                {revised.length > 0 && <th scope="col">Replanned</th>}
              </tr>
            </thead>
            <tbody>{slots.map((slot, i) => (
              <tr key={slot.timestamp}>
                <th scope="row">{clock(slot.timestamp)}</th>
                <td>{clockIst(slot.timestamp)}</td>
                <td>{slot.gco2_per_kwh}</td>
                <td>{fixed(slot.tariff_inr_per_kwh, 2)} ({slot.tariff_band})</td>
                <td>{independent[i]}</td>
                <td>{asap[i] ?? "—"}</td>
                <td>{pureCoord[i] ?? "—"}</td>
                {guaranteed.length > 0 && <td>{guaranteed[i] ?? "—"}</td>}
                {revised.length > 0 && <td>{revised[i]}</td>}
              </tr>
            ))}</tbody>
          </table>
        </div>
      </details>
    </section>
  );
}

export default function FeederReplay() {
  const [auth] = useState(() => getSupabase());
  const [user, setUser] = useState<User | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  // Back/Forward can restore an older RSC payload while the address bar has
  // the updated query. Next's client search params follow the restored URL.
  const query = useSearchParams().toString();
  const selection = useMemo(() => readSelection(query), [query]);
  const [retry, setRetry] = useState(0);
  const request = `${retry}:${query}`;
  const [result, setResult] = useState<
    { request: string; data: Replay } | { request: string; error: "unavailable" | "failed" } | null
  >(null);

  useEffect(() => {
    if (!auth) {
      queueMicrotask(() => setAuthReady(true));
      return;
    }
    return onAuthStateChanged(auth, (u) => {
      setUser(u);
      if (!u) setResult(null);
      setAuthReady(true);
    });
  }, [auth]);

  useEffect(() => {
    if (!authReady || !user) return;
    let active = true;
    getFeederReplay(
      selection.scenario,
      selection.fairness,
      selection.disruption,
      selection.guarantee,
      selection.source,
      selection.objective,
    ).then(
      (data) => { if (active) setResult({ request, data }); },
      (reason: unknown) => {
        if (active) {
          const unavailable = reason instanceof Error && "status" in reason && reason.status === 503;
          setResult({ request, error: unavailable ? "unavailable" : "failed" });
        }
      },
    );
    return () => { active = false; };
  }, [authReady, user, request, selection]);

  if (!authReady) {
    return (
      <main className="grid min-h-screen place-items-center bg-black text-zinc-500">
        <p className="font-mono text-[12px]">loading…</p>
      </main>
    );
  }

  if (!user) {
    return (
      <main className="grid min-h-screen place-items-center bg-black px-6 text-center text-zinc-100">
        <div className="w-full max-w-sm">
          <p className="font-mono text-[11px] uppercase tracking-[0.22em] text-zinc-600">Heliotrope · feeder coordinator</p>
          <h1 className="mt-4 text-3xl font-semibold tracking-tight">Sign in to continue</h1>
          <p className="mt-2 text-sm text-zinc-500">Sign in to access the shared feeder coordinator.</p>
          {!auth && (
            <p className="mx-auto mt-4 max-w-sm text-sm leading-6 text-orange-300">
              Sign-in isn&apos;t configured on this deployment (the Supabase keys are missing).
            </p>
          )}
          <EmailAuthForm auth={auth} destination="coordinator" />
          <p className="mt-6 text-[13px]">
            <Link href="/" className="text-zinc-500 transition hover:text-white">← back home</Link>
          </p>
        </div>
      </main>
    );
  }

  const loading = result?.request !== request;
  const replay = !loading && result && "data" in result ? result.data : null;
  const error = !loading && result && "error" in result ? result.error : null;

  function update(change: Partial<ReplaySelection>) {
    // The browser updates the URL synchronously. An adjacent control click can
    // arrive before React renders the corresponding search params.
    const params = new URLSearchParams(window.location.search);
    const next = { ...readSelection(params.toString()), disruption: false, ...change };
    if (next.scenario === "short-deadline") next.guarantee = false;
    params.set("scenario", next.scenario);
    params.set("fairness", next.fairness);
    params.set("source", next.source);
    params.set("objective", next.objective);
    if (next.guarantee) params.set("guarantee", "true");
    else params.delete("guarantee");
    if (next.disruption) params.set("disruption", "true");
    else params.delete("disruption");
    window.history.replaceState(null, "", `?${params}${window.location.hash}`);
  }

  const coordinatedBase = replay?.comparison.coordinated;
  const guaranteedPlan = replay?.comparison.guaranteed;
  const usingGuarantee = Boolean(selection.guarantee && guaranteedPlan && replay?.active_plan === "guaranteed");
  const activeCoordinated = usingGuarantee && guaranteedPlan ? guaranteedPlan : coordinatedBase;
  const independent = replay?.comparison.independent;
  const asap = replay?.comparison.asap;
  const solver = replay?.comparison.solver;
  const recovery = replay?.recovery;
  const hasPlan = activeCoordinated?.status === "OPTIMAL" || activeCoordinated?.status === "FEASIBLE";
  const activeCostInr = usingGuarantee
    ? replay?.comparison.costs_inr.guaranteed
    : replay?.comparison.costs_inr.coordinated;
  const asapCostInr = replay?.comparison.costs_inr.asap;
  const co2Diff = hasPlan && asap?.co2_kg != null && activeCoordinated?.metrics.total_co2_kg != null
    ? activeCoordinated.metrics.total_co2_kg - asap.co2_kg
    : null;
  const costDiff = hasPlan && asapCostInr != null && activeCostInr != null
    ? activeCostInr - asapCostInr
    : null;
  const activeDepPlan = replay?.early_departure?.plans.find(
    (p) => p.id === (usingGuarantee ? "guaranteed" : "coordinated"),
  );
  const readyBays = activeDepPlan && activeDepPlan.stranded_bays_at_checkpoint != null && replay?.early_departure
    ? replay.early_departure.bays.length - activeDepPlan.stranded_bays_at_checkpoint
    : null;
  const readinessCost = replay?.early_departure?.carbon_cost_of_readiness_kg ?? replay?.early_departure?.guarantee_extra_co2_kg ?? null;

  const activeSourceType = replay?.carbon.type ?? (selection.source === "live" ? "LIVE" : "AUDITED");
  const campus = selection.scenario === "campus-microgrid";
  const comfortBand = replay?.thermal_comfort_band_c;

  return (
    <main className={styles.shell}>
      <div className={styles.gridBg} aria-hidden="true" />
      <div className={styles.workspace}>
        <header className={styles.nav}>
          <div className={styles.brandGroup}>
            <Link href="/" className={styles.brand}>Heliotrope</Link>
            <span className={styles.routeTag}>Feeder coordinator</span>
          </div>
          <div className={styles.navRight}>
            <Link href="/dashboard" className={styles.navLink}>Household dashboard</Link>
            <span className={styles.userChip}>{user.displayName ?? user.email}</span>
            <button
              type="button"
              onClick={() => setMenuOpen((v) => !v)}
              aria-label="Account menu"
              className={styles.menuBtn}
            >
              ⋮
            </button>
            {menuOpen && (
              <>
                <button type="button" aria-label="Close menu" onClick={() => setMenuOpen(false)} className={styles.menuBackdrop} />
                <div className={styles.menu}>
                  <Link href="/account">Account</Link>
                  <button
                    type="button"
                    disabled={signingOut}
                    onClick={async () => {
                      if (!auth) return;
                      setSigningOut(true);
                      try {
                        await signOut(auth);
                      } finally {
                        setSigningOut(false);
                        setMenuOpen(false);
                      }
                    }}
                  >
                    {signingOut ? "Signing out…" : "Sign out"}
                  </button>
                </div>
              </>
            )}
          </div>
        </header>

        <section className={styles.hero}>
          <div>
            <p className={styles.eyebrow}>Shared feeder · coordination</p>
            <h1>Shared feeder coordinator</h1>
            <p className={styles.heroDesc}>
              {campus
                ? "Two EV bays, two geyser banks, a water pump, and a laundry share a 25 kW hostel feeder with 3 kW reserved for lighting and lifts."
                : "Six 8 kW charging bays share a 20 kW feeder with 2 kW of background demand. Compare independent charging, coordinated schedules, and missed-start recovery on the selected grid data."}
            </p>
          </div>
          <div className={styles.context}>
            <div className={styles.contextTitle}>
              <i className={activeSourceType === "LIVE" ? styles.dotLive : activeSourceType === "AUDITED" ? styles.dotAudited : styles.dotCached} aria-hidden="true" />
              <strong>
                {selection.source === "india" ? "India Western Grid (IN-WE)" : activeSourceType === "LIVE"
                  ? "Live NESO grid feed"
                  : activeSourceType === "AUDITED"
                    ? "Audited Dec 1 NESO actuals"
                    : "Cached real snapshot"}
              </strong>
            </div>
            <span>
              {replay
                ? `${replay.carbon.date ? `${replay.carbon.date} · ` : ""}${clock(replay.carbon.window_start)}–${clock(replay.carbon.window_end)} UTC (${clockIst(replay.carbon.window_start)}–${clockIst(replay.carbon.window_end)} IST)`
                : "6 h (12 × 30-min slots) · MPERC ToD"}
            </span>
            {replay?.carbon.temporal_granularity === "hourly" && <span>Hourly readings mapped to 30-min slots</span>}
            {replay?.carbon.any_estimated && <span>Includes Electricity Maps estimates</span>}
          </div>
        </section>

        <section className={styles.controlBox} aria-label="Simulation controls">
          <div className={styles.controls}>
            <label><span id="feeder-scenario-label">Scenario</span>
              <select
                className={styles.selectInput}
                aria-labelledby="feeder-scenario-label"
                value={selection.scenario}
                disabled={loading}
                onChange={(e) => update({ scenario: e.target.value as FeederScenario })}
              >
                <option value="shared-feeder">Shared charging (6 h)</option>
                <option value="short-deadline">All bays due in two hours</option>
                <option value="campus-microgrid">Campus hostel feeder (mixed loads)</option>
              </select>
            </label>
            <fieldset disabled={loading}>
              <legend>Grid data</legend>
              <div className={styles.segmented}>
                <button type="button" aria-pressed={selection.source === "live"} onClick={() => update({ source: "live", disruption: selection.disruption })}>Live NESO now</button>
                <button type="button" aria-pressed={selection.source === "audited"} onClick={() => update({ source: "audited", disruption: selection.disruption })}>Audited Dec 1 actuals</button>
                <button type="button" aria-pressed={selection.source === "india"} onClick={() => update({ source: "india", disruption: selection.disruption })}>India Western Grid (IN-WE)</button>
              </div>
            </fieldset>
            <fieldset disabled={loading}>
              <legend>Objective</legend>
              <div className={`${styles.segmented} ${styles.objectives}`}>
                {(["carbon", "balanced", "cost"] as const).map((objective) => (
                  <button key={objective} type="button" aria-pressed={selection.objective === objective}
                    onClick={() => update({ objective })}>{objectiveLabels[objective]}</button>
                ))}
              </div>
            </fieldset>
            {selection.scenario !== "short-deadline" && (
              <fieldset disabled={loading}>
                <legend>Readiness policy</legend>
                <div className={styles.segmented}>
                  <button type="button" aria-pressed={!selection.guarantee} onClick={() => update({ guarantee: false })}>Pure</button>
                  <button type="button" aria-pressed={selection.guarantee} onClick={() => update({ guarantee: true })}>Minimum-charge guarantee</button>
                </div>
              </fieldset>
            )}
          </div>
          <details className={styles.solverOptions}>
            <summary>Solver options</summary>
            <fieldset disabled={loading}>
              <legend>Fairness objective</legend>
              <div className={styles.segmented}>
                <button type="button" aria-pressed={selection.fairness === "MAX"} onClick={() => update({ fairness: "MAX" })}>Worst-case delay</button>
                <button type="button" aria-pressed={selection.fairness === "AVG"} onClick={() => update({ fairness: "AVG" })}>Average delay</button>
              </div>
            </fieldset>
          </details>
        </section>

        <div aria-busy={loading}>
          {loading && <p role="status" className={styles.status}>Loading grid data and running the feeder comparison…</p>}
          {error && (
            <section className={styles.diagnostic} role="alert" aria-labelledby="feeder-error-title">
              <h2 id="feeder-error-title">{error === "unavailable" ? "Grid data unavailable" : "Could not load the feeder replay"}</h2>
              <p>{error === "unavailable"
                ? `${sourceLabels[selection.source]} data is currently unavailable. Retry or choose another grid source.`
                : "Retry the comparison or choose another grid source."}</p>
              <div className={styles.errorActions}>
                <button type="button" className={styles.primaryBtn} onClick={() => setRetry((n) => n + 1)}>Retry</button>
                {(["live", "audited"] as const).filter((source) => source !== selection.source).map((source) => (
                  <button key={source} type="button" className={styles.primaryBtn} onClick={() => update({ source })}>
                    Switch to {sourceLabels[source]}
                  </button>
                ))}
              </div>
            </section>
          )}
          {!loading && replay && activeCoordinated && independent && asap && !error && <>
            <div className={styles.readout}>
              <div><span>Independent peak</span><strong>{independent.metrics.peak_kw} kW</strong><small className={styles.limit}>{independent.metrics.capacity_violations * replay.slot_minutes} minutes over limit</small></div>
              <div>
                <span>Coordinated peak</span>
                <strong>{hasPlan ? `${activeCoordinated.metrics.peak_kw} kW` : "—"}</strong>
                <small className={hasPlan && activeCoordinated.metrics.capacity_violations === 0 ? styles.readyText : undefined}>
                  {hasPlan ? `${activeCoordinated.metrics.capacity_violations * replay.slot_minutes} minutes over limit` : activeCoordinated.status}
                </small>
              </div>
              {replay.headroom_freed_kw != null && <div>
                <span>Feeder headroom freed</span><strong>{replay.headroom_freed_kw} kW</strong><small>Peak demand avoided</small>
              </div>}
              {!campus && (
              <div>
                <span>Hour-2 readiness</span>
                <strong>{readyBays === null ? "—" : `${readyBays} / ${replay.early_departure?.bays.length ?? 6} bays`}</strong>
                <small className={activeDepPlan?.stranded_bays_at_checkpoint != null
                  ? activeDepPlan.stranded_bays_at_checkpoint === 0 ? styles.readyText : styles.strandedText
                  : undefined}>
                  {activeDepPlan?.stranded_bays_at_checkpoint != null
                    ? `${activeDepPlan.stranded_bays_at_checkpoint} stranded · ≥ 4 kWh floor`
                    : "All bays due at Hour 2"}
                </small>
              </div>
              )}
              <div>
                <span>Delta vs. ASAP</span>
                <strong className={styles.deltaValue}>
                  {co2Diff === null || costDiff === null ? "—" : (
                    <>
                      <em className={`${styles.deltaLine} ${co2Diff < -0.0005 ? styles.deltaGood : co2Diff > 0.0005 ? styles.deltaCost : ""}`}>
                        {signedKg(co2Diff)} CO₂
                      </em>
                      <em className={`${styles.deltaLine} ${costDiff < -0.005 ? styles.deltaGood : costDiff > 0.005 ? styles.deltaCost : ""}`}>
                        {signedInr(costDiff)}
                      </em>
                    </>
                  )}
                </strong>
                <small>
                  {usingGuarantee && readinessCost !== null
                    ? `Readiness cost: ${signedKg(readinessCost)} CO₂ vs. pausable`
                    : `${carbonTypeLabel(replay.carbon)} (${clock(replay.carbon.window_start)}–${clock(replay.carbon.window_end)} UTC)`}
                </small>
              </div>
            </div>

            {!hasPlan && <section className={styles.diagnostic} aria-labelledby="feeder-diagnostic-title">
              <h2 id="feeder-diagnostic-title">{activeCoordinated.status === "INFEASIBLE" ? "The charges cannot fit before the deadline" : "Solver returned no plan"}</h2>
              {replay.diagnostic ? <p>The bays need <strong>{replay.required_kwh} kWh</strong> by {clock(replay.deadline)} UTC. The feeder can supply at most <strong>{replay.diagnostic.available_kwh} kWh</strong> to the bays in that window. A {replay.diagnostic.extension_minutes}-minute extension returned <strong>{replay.diagnostic.retest_status.toLowerCase()}</strong>.</p> : <p>{activeCoordinated.reason}</p>}
            </section>}

            {replay.readiness_frontier && <>
              <SectionDivider label="Readiness & Packing Cliff" />
              <FrontierPanel frontier={replay.readiness_frontier} />
            </>}
            {replay.early_departure && <>
              <SectionDivider label="Early Departure Stress Test" />
              <DepartureComparison
                departure={replay.early_departure}
                slotMinutes={replay.slot_minutes}
                slotCount={replay.slots.length}
                targetKwh={replay.required_kwh / replay.early_departure.bays.length}
              />
            </>}
            {replay.early_departure && replay.comparison.guaranteed && <>
              <SectionDivider label="Four-Strategy Benchmark" />
              <ComparisonMatrix replay={replay} />
            </>}
            <SectionDivider label="Feeder Profile & Grid Signals" />
            <FeederChart
              replay={replay}
              activeCoordinated={activeCoordinated}
              activeLabel={usingGuarantee ? "Minimum-charge guarantee" : objectiveLabels[replay.objective]}
              usingGuarantee={usingGuarantee}
            />
            <SectionDivider label={campus ? "Dispatch Schedule" : "Schedule & Disruption Recovery"} />
            <div className={styles.lower}>
              <section className={styles.dispatch} aria-labelledby="feeder-plan-title">
                <div className={styles.plotHeader}>
                  <h2 id="feeder-plan-title">{campus ? "Campus dispatch" : usingGuarantee ? "Charging plan (2-stage guarantee)" : "Charging plan"}</h2>
                  {hasPlan && <span className={styles.solver}>{activeCoordinated.solver_status}{solver?.solve_time_ms != null ? ` · ${solver.solve_time_ms} ms` : ""}{solver?.relative_gap != null ? ` · ${(100 * solver.relative_gap).toFixed(2)}% gap` : ""}</span>}
                </div>
                {campus && comfortBand
                  ? <p>{replay.baseline_kw} kW of fixed lighting and lifts. {hasPlan && <>Both geyser banks stayed within the verified {comfortBand[0]}–{comfortBand[1]}°C comfort band.</>}</p>
                  : <p>{replay.required_kwh} kWh across six bays. Background demand is {replay.baseline_kw} kW. All charges are due by {clock(replay.deadline)} UTC ({clockIst(replay.deadline)} IST).</p>}
                {hasPlan && <div className={styles.tableScroll}><table>
                  <thead><tr>
                    <th scope="col">{campus ? "Load" : "Bay / stage"}</th>
                    {campus && <th scope="col">Class</th>}
                    <th scope="col">{campus ? "Dispatch window (UTC)" : "Charge window (UTC)"}</th>
                    <th scope="col">{campus ? "Temperature range" : "Delay vs. ASAP"}</th>
                  </tr></thead>
                  <tbody>{activeCoordinated.jobs.map((job) => {
                    const change = recovery && "changes" in recovery ? recovery.changes.find((item) => item.job_id === job.job_id) : undefined;
                    const thermal = job.load_type === "THERMAL";
                    return <tr key={job.job_id}>
                      <th scope="row">{campus ? job.name : bay(job.job_id)}</th>
                      {campus && <td><span className={styles.loadTag} data-type={job.load_type}>
                        {thermal ? "Thermal 45–60°C" : job.load_type === "DEFERRABLE_INTERRUPTIBLE" ? "EV" : "Atomic"}
                      </span></td>}
                      <td>{clock(change?.new_start ?? job.scheduled_start)}–{clock(change?.new_end ?? job.scheduled_end)}</td>
                      <td>{campus
                        ? thermal ? `${fixed(job.thermal_min_c, 3)}–${fixed(job.thermal_max_c, 3)}°C` : "—"
                        : change ? "Replanned" : `${job.delay_minutes} min`}</td>
                    </tr>;
                  })}</tbody>
                </table></div>}
              </section>
              {hasPlan && !campus && <section className={styles.disruption} aria-labelledby="feeder-recovery-title">
                <div className={styles.disruptionBar}>
                  <div>
                    <h2 id="feeder-recovery-title">Missed-start recovery</h2>
                    <p>Replay a charger failing to start under the active policy and see which bays stay frozen.</p>
                  </div>
                  <button type="button" className={styles.compactBtn} onClick={() => update({ disruption: !recovery })}>{recovery ? "Reset replay" : "Simulate missed start"}</button>
                </div>
                {recovery && <div className={styles.event} role="status">
                  <strong>{bay(recovery.job_id)} missed its {clock(recovery.missed_start)} UTC start.</strong>
                  {"changes" in recovery ? <>
                    <p>Plan v{recovery.version} at {clock(recovery.timestamp)} UTC. Peak demand is {Math.max(...recovery.profile_kw)} kW. {recovery.committed_jobs.length > 0 && `${recovery.committed_jobs.map(bay).join(", ")} kept the committed window.`}</p>
                    <ul>{recovery.changes.map((item) => <li key={item.job_id}>{bay(item.job_id)} moved from {clock(item.previous_start)} to {clock(item.new_start)} UTC</li>)}</ul>
                  </> : <p>{recovery.reason}</p>}
                </div>}
              </section>}
            </div>
          </>}
        </div>
      </div>
    </main>
  );
}
