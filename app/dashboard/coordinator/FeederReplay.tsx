"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getFeederReplay } from "@/lib/api/client";
import type { EarlyDeparture, FeederReplay as Replay, FeederScenario } from "@/lib/api/types";
import styles from "./feeder.module.css";

type Fairness = "AVG" | "MAX";

function clock(value: string | null) {
  return value ? new Date(value).toISOString().slice(11, 16) : "—";
}

function bay(id: string) {
  return id.replace("bay-", "Bay ");
}

function fixed(value: number | null, places = 1) {
  return value === null ? "—" : value.toFixed(places);
}

const departurePlans = {
  asap: { label: "Centralized ASAP", color: styles.asap },
  coordinated: { label: "Carbon + delay", color: styles.coordinated },
  guaranteed: { label: "Early-charge guarantee", color: styles.revised },
};

function elapsed(minutes: number) {
  if (minutes < 60) return `${minutes} min`;
  const remainder = minutes % 60;
  return `${Math.floor(minutes / 60)} h${remainder ? ` ${remainder} min` : ""}`;
}

function DepartureComparison({ departure, slotMinutes, slotCount, targetKwh }: {
  departure: EarlyDeparture; slotMinutes: number; slotCount: number; targetKwh: number;
}) {
  const [selectedBay, setBay] = useState(departure.bays[0]);
  const [leaveSlot, setLeaveSlot] = useState(departure.checkpoint_minutes / slotMinutes);
  const leaveTime = elapsed(leaveSlot * slotMinutes);
  const checkpoint = elapsed(departure.checkpoint_minutes);
  const extra = departure.guarantee_extra_co2_kg;

  return (
    <section className={styles.departure} aria-labelledby="departure-title">
      <div className={styles.plotHeader}>
        <div>
          <h2 id="departure-title">What if you unplug early?</h2>
          <p>Each bay needs {departure.minimum_kwh} kWh by {checkpoint} to meet the early-charge guarantee.</p>
        </div>
        <div className={styles.departureControls}>
          <label>Charging bay
            <select value={selectedBay} onChange={(event) => setBay(event.target.value)}>
              {departure.bays.map((id) => <option key={id} value={id}>{bay(id)}</option>)}
            </select>
          </label>
          <label className={styles.unplug}>Unplug after <strong>{leaveTime}</strong>
            <input type="range" min={0} max={slotCount} step={1} value={leaveSlot} aria-valuetext={leaveTime}
              onChange={(event) => setLeaveSlot(event.target.valueAsNumber)} />
          </label>
        </div>
      </div>
      <table aria-label={`Charging comparison for ${bay(selectedBay)} after ${leaveTime}`}>
        <thead><tr><th scope="col">Schedule</th><th scope="col">Charge at unplug</th><th scope="col">Est. plan CO₂</th></tr></thead>
        <tbody>
          {departure.plans.map((plan) => {
            const { label, color } = departurePlans[plan.id];
            const charge = plan.charged_kwh_by_bay[selectedBay]?.[leaveSlot];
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
                <td>{plan.co2_kg === null ? "—" : `${fixed(plan.co2_kg, 3)} kg`}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {extra !== null && <p className={styles.guaranteeCost}>
        Guarantee cost <strong>{fixed(extra, 3)} kg CO₂</strong> compared with the same pausable chargers without the minimum.
      </p>}
    </section>
  );
}

function FeederChart({ replay }: { replay: Replay }) {
  const { comparison, recovery, slots, capacity_kw: cap } = replay;
  const independent = comparison.independent.aggregate_profile.map((point) => point.total_kw);
  const coordinated = comparison.coordinated.aggregate_profile.map((point) => point.total_kw);
  const asap = comparison.asap.profile_kw;
  const revised = recovery && "profile_kw" in recovery ? recovery.profile_kw : [];
  const peak = Math.ceil(Math.max(cap, ...independent, ...coordinated, ...asap, ...revised) / 10) * 10;
  const hasPlan = coordinated.length > 0;
  const carbonMax = Math.max(1, ...slots.map((slot) => slot.gco2_per_kwh));

  return (
    <section className={styles.plotPanel} aria-labelledby="feeder-chart-title">
      <div className={styles.plotHeader}>
        <h2 id="feeder-chart-title">Feeder demand</h2>
        <ul className={styles.legend}>
          <li><i className={styles.independent} />Independent</li>
          {asap.length > 0 && <li><i className={styles.asap} />Centralized ASAP</li>}
          {hasPlan && <li><i className={styles.coordinated} />Coordinated</li>}
          {revised.length > 0 && <li><i className={styles.revised} />Replanned</li>}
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
            <div key={slot.timestamp} className={styles.column} title={`${clock(slot.timestamp)} UTC · Independent ${independent[i]} kW${asap.length ? ` · ASAP ${asap[i]} kW` : ""}${hasPlan ? ` · Coordinated ${coordinated[i]} kW` : ""}${revised.length ? ` · Replanned ${revised[i]} kW` : ""}`}>
              <i className={styles.independent} style={{ height: `${100 * independent[i] / peak}%` }}>
                {independent[i] > cap && <b style={{ height: `${100 * (independent[i] - cap) / independent[i]}%` }} />}
              </i>
              {asap.length > 0 && <i className={styles.asap} style={{ height: `${100 * asap[i] / peak}%` }} />}
              {hasPlan && <i className={styles.coordinated} style={{ height: `${100 * coordinated[i] / peak}%` }} />}
              {revised.length > 0 && <i className={styles.revised} style={{ height: `${100 * revised[i] / peak}%` }} />}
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
          {slots.map((slot) => <i key={slot.timestamp} title={`${clock(slot.timestamp)} UTC · ${slot.gco2_per_kwh} gCO₂/kWh`} style={{ opacity: 0.18 + 0.82 * slot.gco2_per_kwh / carbonMax }} />)}
        </div>
        <div className={styles.plotLabels}>
          <span>Grid intensity in gCO₂/kWh</span>
          <span>{replay.carbon.url ? <><a href={replay.carbon.url}>{replay.carbon.label}</a> <time dateTime={slots[0].timestamp.slice(0, 10)}>{slots[0].timestamp.slice(0, 10)}</time></> : replay.carbon.label}</span>
        </div>
      </div>
      <details className={styles.data}>
        <summary>View 30-minute readings</summary>
        <table>
          <caption>Feeder demand in kW</caption>
          <thead><tr><th scope="col">UTC</th><th scope="col">Grid gCO₂/kWh</th><th scope="col">Independent</th><th scope="col">ASAP</th><th scope="col">Coordinated</th>{revised.length > 0 && <th scope="col">Replanned</th>}</tr></thead>
          <tbody>{slots.map((slot, i) => (
            <tr key={slot.timestamp}><th scope="row">{clock(slot.timestamp)}</th><td>{slot.gco2_per_kwh}</td><td>{independent[i]}</td><td>{asap[i] ?? "—"}</td><td>{coordinated[i] ?? "—"}</td>{revised.length > 0 && <td>{revised[i]}</td>}</tr>
          ))}</tbody>
        </table>
      </details>
    </section>
  );
}

export default function FeederReplay({ initialScenario, initialFairness, initialDisruption }: {
  initialScenario: FeederScenario; initialFairness: Fairness; initialDisruption: boolean;
}) {
  const [selection, setSelection] = useState({ scenario: initialScenario, fairness: initialFairness, disruption: initialDisruption });
  const [request, setRequest] = useState(0);
  const [result, setResult] = useState<{ request: number; data: Replay } | { request: number; error: string } | null>(null);
  const loading = result?.request !== request;
  const replay = result && "data" in result ? result.data : null;
  const error = !loading && result && "error" in result ? result.error : null;

  useEffect(() => {
    let active = true;
    getFeederReplay(selection.scenario, selection.fairness, selection.disruption).then(
      (data) => { if (active) setResult({ request, data }); },
      (reason: unknown) => {
        if (active) setResult({ request, error: reason instanceof Error ? reason.message : "Unable to load the feeder replay." });
      },
    );
    return () => { active = false; };
  }, [request, selection]);

  function update(scenario: FeederScenario, fairness: Fairness, disruption = false) {
    setSelection({ scenario, fairness, disruption });
    setRequest((n) => n + 1);
    const query = new URLSearchParams({ scenario, fairness });
    if (disruption) query.set("disruption", "true");
    window.history.replaceState(null, "", `?${query}`);
  }

  const coordinated = replay?.comparison.coordinated;
  const independent = replay?.comparison.independent;
  const asap = replay?.comparison.asap;
  const solver = replay?.comparison.solver;
  const recovery = replay?.recovery;
  const hasPlan = coordinated?.status === "OPTIMAL" || coordinated?.status === "FEASIBLE";
  const delay = hasPlan ? Math.max(...coordinated.participants.map((part) => part.delay_minutes / part.job_count)) : null;
  const delta = hasPlan && asap?.co2_kg != null && coordinated.metrics.total_co2_kg != null
    ? asap.co2_kg - coordinated.metrics.total_co2_kg : null;

  return (
    <main className={styles.shell}>
      <nav className={styles.nav} aria-label="Site"><Link href="/">Heliotrope</Link><Link href="/dashboard">Household dashboard</Link></nav>
      <div className={styles.workspace}>
        <header className={styles.hero}>
          <div>
            <h1>Shared feeder coordinator</h1>
            <p>Six charging bays share one feeder. See how they can use cleaner power, stay within the feeder limit, and recover from a missed start.</p>
          </div>
          <div className={styles.context}><strong>Charging replay</strong><span>Simulated loads and events</span></div>
        </header>

        <div className={styles.controls}>
          <label>Scenario<select value={selection.scenario} disabled={loading} onChange={(e) => update(e.target.value === "short-deadline" ? "short-deadline" : "shared-feeder", selection.fairness)}>
            <option value="shared-feeder">Shared overnight charging</option><option value="short-deadline">All bays due in two hours</option>
          </select></label>
          <fieldset disabled={loading}>
            <legend>Fairness objective</legend>
            <button type="button" aria-pressed={selection.fairness === "AVG"} onClick={() => update(selection.scenario, "AVG")}>Average delay</button>
            <button type="button" aria-pressed={selection.fairness === "MAX"} onClick={() => update(selection.scenario, "MAX")}>Worst-case delay</button>
          </fieldset>
        </div>
        <div aria-busy={loading}>
          {loading && <p role="status" className={styles.status}>Running the feeder comparison…</p>}
          {error && <p role="alert" className={styles.status}>{error} <button type="button" onClick={() => setRequest((n) => n + 1)}>Retry comparison</button></p>}
          {!loading && replay && coordinated && independent && asap && !error && <>
            <div className={styles.readout}>
              <div><span>Independent peak</span><strong>{fixed(independent.metrics.peak_kw, 0)} kW</strong><small className={styles.limit}>{independent.metrics.capacity_violations * replay.slot_minutes} minutes over limit</small></div>
              <div><span>Coordinated peak</span><strong>{hasPlan ? `${fixed(coordinated.metrics.peak_kw, 0)} kW` : "—"}</strong><small>{hasPlan ? `${coordinated.metrics.capacity_violations * replay.slot_minutes} minutes over limit` : coordinated.status}</small></div>
              <div><span>Longest mean bay delay</span><strong>{delay === null ? "—" : `${fixed(delay, 0)} min`}</strong><small>Compared with centralized ASAP</small></div>
              <div><span>{delta !== null && delta < 0 ? "Extra CO₂ vs. ASAP" : "CO₂ avoided vs. ASAP"}</span><strong>{delta === null ? "—" : `${fixed(Math.abs(delta), 2)} kg`}</strong><small>{replay.carbon.type === "SYNTHETIC" ? "Simulated intensity" : "Estimated from historical intensity"}</small></div>
            </div>

            {!hasPlan && <section className={styles.diagnostic} aria-labelledby="feeder-diagnostic-title">
              <h2 id="feeder-diagnostic-title">{coordinated.status === "INFEASIBLE" ? "The charges cannot fit before the deadline" : "Solver returned no plan"}</h2>
              {replay.diagnostic ? <p>The bays need <strong>{replay.required_kwh} kWh</strong> by {clock(replay.deadline)} UTC. The feeder can supply at most <strong>{replay.diagnostic.available_kwh} kWh</strong> to the bays in that window. A {replay.diagnostic.extension_minutes}-minute extension returned <strong>{replay.diagnostic.retest_status.toLowerCase()}</strong>.</p> : <p>{coordinated.reason}</p>}
            </section>}

            {replay.early_departure && <DepartureComparison
              departure={replay.early_departure}
              slotMinutes={replay.slot_minutes}
              slotCount={replay.slots.length}
              targetKwh={replay.required_kwh / replay.early_departure.bays.length}
            />}
            <FeederChart replay={replay} />
            <div className={styles.lower}>
              <section className={styles.dispatch} aria-labelledby="feeder-plan-title">
                <div className={styles.plotHeader}><h2 id="feeder-plan-title">Charging plan</h2>{hasPlan && <span className={styles.solver}>{coordinated.solver_status}{solver?.solve_time_ms != null ? ` · ${solver.solve_time_ms} ms` : ""}{solver?.relative_gap != null ? ` · ${(100 * solver.relative_gap).toFixed(2)}% gap` : ""}</span>}</div>
                <p>{replay.required_kwh} kWh across six bays. Background demand is {replay.baseline_kw} kW. All charges are due by {clock(replay.deadline)} UTC.</p>
                {hasPlan && <table>
                  <thead><tr><th scope="col">Bay</th><th scope="col">Charge window (UTC)</th><th scope="col">Delay vs. ASAP</th></tr></thead>
                  <tbody>{coordinated.jobs.map((job) => {
                    const change = recovery && "changes" in recovery ? recovery.changes.find((item) => item.job_id === job.job_id) : undefined;
                    return <tr key={job.job_id}><th scope="row">{job.name}</th><td>{clock(change?.new_start ?? job.scheduled_start)}–{clock(change?.new_end ?? job.scheduled_end)}</td><td>{change ? "Replanned" : `${job.delay_minutes} min`}</td></tr>;
                  })}</tbody>
                </table>}
              </section>
              {hasPlan && <section className={styles.disruption} aria-labelledby="feeder-recovery-title">
                <h2 id="feeder-recovery-title">Missed-start recovery</h2>
                <p>Replay a charger failing to start. See which bays move and which keep their committed slots.</p>
                <button type="button" onClick={() => update(selection.scenario, selection.fairness, !recovery)}>{recovery ? "Reset replay" : "Simulate missed start"}</button>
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
