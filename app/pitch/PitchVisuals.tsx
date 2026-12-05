"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import styles from "./pitch.module.css";

type SceneId = 1 | 2 | 3 | 4 | 5;
type Scene1Mode = "independent" | "asap" | "carbon" | "heliotrope";
type FloorOption = 0 | 2 | 4 | 6 | 8;
type Scene3Mode = "carbon" | "balanced";
type Scene4Step = 1 | 2 | 3;
type Scene5Mode = "independent" | "coordinated";

const SCENES: ReadonlyArray<{ id: SceneId; name: string }> = [
  { id: 1, name: "Feeder" },
  { id: 2, name: "Cliff" },
  { id: 3, name: "ToD Shift" },
  { id: 4, name: "Recovery" },
  { id: 5, name: "Hostel" },
];

const SCENE1_MODES: ReadonlyArray<{ id: Scene1Mode; label: string }> = [
  { id: "independent", label: "1. Independent" },
  { id: "asap", label: "2. ASAP" },
  { id: "carbon", label: "3. Pure Carbon" },
  { id: "heliotrope", label: "4. Heliotrope" },
];

const SCENE1_DATA: Record<
  Scene1Mode,
  {
    pipeTotalKw: number;
    pipeEvKw: number;
    activeWires: number[];
    overload: boolean;
    pipeNote: string;
    baysKwh: number[];
    readyCount: string;
    strandedSub: string;
    co2Label: string;
    co2Sub: string;
    costLabel: string;
    costSub: string;
  }
> = {
  independent: {
    pipeTotalKw: 50,
    pipeEvKw: 48,
    activeWires: [1, 2, 3, 4, 5, 6],
    overload: true,
    pipeNote: "50 kW · 60 min OVERLOAD — BREAKER TRIPS",
    baysKwh: [0, 0, 0, 0, 0, 0],
    readyCount: "0 / 6",
    strandedSub: "Breaker trips at t=0",
    co2Label: "0 kWh",
    co2Sub: "Feeder offline",
    costLabel: "Trip",
    costSub: "6/6 unserved",
  },
  asap: {
    pipeTotalKw: 18,
    pipeEvKw: 16,
    activeWires: [1, 2],
    overload: false,
    pipeNote: "18 kW SAFE (20 kW cap)",
    baysKwh: [8.0, 8.0, 8.0, 8.0, 0, 0],
    readyCount: "4 / 6",
    strandedSub: "2/6 stranded",
    co2Label: "34.384 kg",
    co2Sub: "Baseline",
    costLabel: "₹392.00",
    costSub: "Baseline ToD",
  },
  carbon: {
    pipeTotalKw: 18,
    pipeEvKw: 16,
    activeWires: [],
    overload: false,
    pipeNote: "18 kW SAFE · deferred past Hour 2",
    baysKwh: [0, 0, 0, 0, 0, 0],
    readyCount: "0 / 6",
    strandedSub: "6/6 stranded at Hour 2",
    co2Label: "26.992 kg",
    co2Sub: "-21.5% CO2 vs ASAP",
    costLabel: "₹291.20",
    costSub: "-25.7% ₹ vs ASAP",
  },
  heliotrope: {
    pipeTotalKw: 18,
    pipeEvKw: 16,
    activeWires: [3, 4],
    overload: false,
    pipeNote: "18 kW SAFE · 32 kW headroom freed",
    baysKwh: [4.0, 4.0, 4.0, 4.0, 4.0, 4.0],
    readyCount: "6 / 6",
    strandedSub: "0/6 stranded · 4.0 kWh floor",
    co2Label: "30.120 kg",
    co2Sub: "-12.4% CO2 vs ASAP",
    costLabel: "₹324.80",
    costSub: "-17.1% ₹ vs ASAP",
  },
};

const TOD_SLOTS: ReadonlyArray<{
  time: string;
  band: "night" | "peak" | "solar";
  rate: string;
  fixedLoad: boolean;
}> = [
  { time: "05:30", band: "night", rate: "₹7.00", fixedLoad: false },
  { time: "06:00", band: "peak", rate: "₹8.40", fixedLoad: true },
  { time: "06:30", band: "peak", rate: "₹8.40", fixedLoad: true },
  { time: "07:00", band: "peak", rate: "₹8.40", fixedLoad: true },
  { time: "07:30", band: "peak", rate: "₹8.40", fixedLoad: false },
  { time: "08:00", band: "peak", rate: "₹8.40", fixedLoad: false },
  { time: "08:30", band: "peak", rate: "₹8.40", fixedLoad: false },
  { time: "09:00", band: "solar", rate: "₹5.60", fixedLoad: true },
  { time: "09:30", band: "solar", rate: "₹5.60", fixedLoad: true },
  { time: "10:00", band: "solar", rate: "₹5.60", fixedLoad: false },
  { time: "10:30", band: "solar", rate: "₹5.60", fixedLoad: true },
  { time: "11:00", band: "solar", rate: "₹5.60", fixedLoad: false },
];

function useAnimatedNumber(target: number, durationMs = 500): number {
  const [value, setValue] = useState(target);
  const currentRef = useRef(target);

  useEffect(() => {
    const startVal = currentRef.current;
    if (Math.abs(startVal - target) < 0.0001) return;
    const startTime = performance.now();
    let frameId = 0;

    const tick = (now: number) => {
      const t = Math.min(1, (now - startTime) / durationMs);
      const eased = 1 - Math.pow(1 - t, 3);
      const next = startVal + (target - startVal) * eased;
      currentRef.current = next;
      setValue(next);
      if (t < 1) frameId = requestAnimationFrame(tick);
    };

    frameId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frameId);
  }, [target, durationMs]);

  return value;
}

function useReplayPulse(trigger: string | number, skipZero = false): boolean {
  const [resetting, setResetting] = useState(false);

  useEffect(() => {
    if (skipZero && trigger === 0) return;
    let inner = 0;
    const outer = requestAnimationFrame(() => {
      setResetting(true);
      inner = requestAnimationFrame(() => setResetting(false));
    });
    return () => {
      cancelAnimationFrame(outer);
      cancelAnimationFrame(inner);
    };
  }, [trigger, skipZero]);

  return resetting;
}

function LockIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="4" y="11" width="16" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </svg>
  );
}

function ArrowRightIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M5 12h14" />
      <path d="m13 6 6 6-6 6" />
    </svg>
  );
}

/* ---------------- SCENE 1 ---------------- */
function Scene1Feeder({ replayKey }: { replayKey: number }) {
  const [mode, setMode] = useState<Scene1Mode>("independent");
  const [storyPlaying, setStoryPlaying] = useState(false);
  const animateZero = useReplayPulse(`${replayKey}-${mode}`);

  useEffect(() => {
    if (!storyPlaying) return;
    const order: Scene1Mode[] = ["independent", "asap", "carbon", "heliotrope"];
    const timer = window.setInterval(() => {
      setMode((prev) => {
        const nextIdx = (order.indexOf(prev) + 1) % order.length;
        if (nextIdx === 0) {
          setStoryPlaying(false);
          return "heliotrope";
        }
        return order[nextIdx];
      });
    }, 3200);
    return () => window.clearInterval(timer);
  }, [storyPlaying]);

  const data = SCENE1_DATA[mode];
  const scaleMax = 52;
  const lightsPct = (2 / scaleMax) * 100;
  const evPct = animateZero ? 0 : (data.pipeEvKw / scaleMax) * 100;
  const capPct = (20 / scaleMax) * 100;

  return (
    <div className={styles.stage}>
      <div className={styles.stageTop}>
        <div className={styles.segmented} role="group" aria-label="Dispatch mode selector">
          {SCENE1_MODES.map((item) => (
            <button
              key={item.id}
              type="button"
              className={styles.segmentedBtn}
              aria-pressed={mode === item.id}
              onClick={() => {
                setStoryPlaying(false);
                setMode(item.id);
              }}
            >
              {item.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          className={`${styles.quietBtn} ${storyPlaying ? styles.quietBtnActive : ""}`}
          onClick={() => {
            if (storyPlaying) {
              setStoryPlaying(false);
            } else {
              setMode("independent");
              setStoryPlaying(true);
            }
          }}
        >
          {storyPlaying ? "Pause story" : "Play Story"}
        </button>
      </div>

      <div className={styles.stageBody}>
        <div className={styles.statStrip}>
          <div className={styles.statItem}>
            <span className={styles.statLabel}>Feeder Peak</span>
            <strong className={`${styles.statValue} ${data.overload ? styles.crimson : styles.emerald}`}>
              {data.pipeTotalKw}.0 kW
            </strong>
            <span className={styles.statSub}>
              {data.overload ? "Breaker trips" : mode === "heliotrope" ? "32 kW headroom freed" : "20 kW cap"}
            </span>
          </div>

          <div className={styles.statItem}>
            <span className={styles.statLabel}>Hour-2 Ready</span>
            <strong className={`${styles.statValue} ${mode === "heliotrope" ? styles.emerald : styles.crimson}`}>
              {data.readyCount}
            </strong>
            <span className={styles.statSub}>{data.strandedSub}</span>
          </div>

          <div className={styles.statItem}>
            <span className={styles.statLabel}>Grid CO2</span>
            <strong className={styles.statValue}>{data.co2Label}</strong>
            <span className={styles.statSub}>{data.co2Sub}</span>
          </div>

          <div className={styles.statItem}>
            <span className={styles.statLabel}>MPERC ToD</span>
            <strong className={styles.statValue}>{data.costLabel}</strong>
            <span className={styles.statSub}>{data.costSub}</span>
          </div>
        </div>

        <div className={styles.pipeHeader}>
          <span>20 kW Transformer Pipe (2 kW lights + 18 kW EV headroom)</span>
          <span className={data.overload ? styles.crimson : mode === "heliotrope" ? styles.emerald : styles.cyan}>
            {data.pipeNote}
          </span>
        </div>

        <div className={styles.pipeTrack}>
          <div className={styles.pipeLights} style={{ width: `${lightsPct}%` }}>
            2
          </div>
          <div
            className={styles.pipeEv}
            style={{
              left: `${lightsPct}%`,
              width: `${evPct}%`,
              backgroundColor: data.overload
                ? "#ef4444"
                : data.activeWires.length === 0
                ? "rgba(56, 189, 248, 0.25)"
                : mode === "heliotrope"
                ? "#22c55e"
                : "#38bdf8",
              color: data.overload ? "#ffffff" : data.activeWires.length === 0 ? "#bae6fd" : "#02130a",
            }}
          >
            {data.overload
              ? "48 kW EV (6 x 8 kW)"
              : data.activeWires.length === 0
              ? "16 kW deferred"
              : "16 kW (2 x 8 kW)"}
          </div>
          <div className={styles.pipeCap} style={{ left: `${capPct}%` }}>
            <span className={styles.pipeCapText}>20 kW cap</span>
          </div>
        </div>

        <svg className={styles.wireSvg} viewBox="0 0 1200 58" aria-hidden="true">
          <line x1="80" y1="6" x2="1120" y2="6" stroke="rgba(255,255,255,0.12)" strokeWidth="2" />
          {[1, 2, 3, 4, 5, 6].map((bay, idx) => {
            const x = 100 + idx * 200;
            const active = data.activeWires.includes(bay);
            const color = data.overload
              ? "#ef4444"
              : active
              ? mode === "heliotrope"
                ? "#22c55e"
                : "#38bdf8"
              : "rgba(255,255,255,0.1)";
            return (
              <path
                key={bay}
                d={`M 600 6 C 600 32, ${x} 24, ${x} 54`}
                fill="none"
                stroke={color}
                strokeWidth={active ? 2.6 : 1.25}
                className={active ? (data.overload ? styles.wireFlowFast : styles.wireFlow) : undefined}
              />
            );
          })}
        </svg>

        <div className={styles.bayGrid}>
          {data.baysKwh.map((kwh, idx) => {
            const ready = kwh >= 4.0;
            const fillPct = animateZero ? 0 : (kwh / 8.0) * 100;
            const barColor = ready ? (mode === "heliotrope" ? "#22c55e" : "#38bdf8") : "#ef4444";
            return (
              <div key={idx} className={styles.bayItem}>
                <div className={styles.bayHead}>
                  <span>Bay {idx + 1}</span>
                  <span>8 kW</span>
                </div>
                <div className={styles.bayBar}>
                  <div className={styles.bayFill} style={{ width: `${fillPct}%`, backgroundColor: barColor }} />
                  <div className={styles.bayFloorTick} />
                </div>
                <div className={styles.bayMetric}>{kwh.toFixed(1)} kWh</div>
                <div className={`${styles.bayState} ${ready ? styles.emerald : styles.crimson}`}>
                  {ready ? (kwh === 8 ? "FULL" : "READY") : mode === "independent" ? "TRIP" : "STRANDED"}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className={styles.stageFoot}>
        <span>India Western Grid (IN-WE), 2026-12-05 (05:30-11:30 IST) + MPERC FY 2026-27 HT ToD</span>
        <span>Dashed tick = 4.0 kWh Hour-2 floor</span>
      </div>
    </div>
  );
}

/* ---------------- SCENE 2 ---------------- */
function Scene2PackingCliff({ replayKey }: { replayKey: number }) {
  const [floor, setFloor] = useState<FloorOption>(0);
  const animateZero = useReplayPulse(`${replayKey}-${floor}`);

  const demand = 6 * floor;
  const continuousFits = demand <= 36;
  const discreteFits = demand <= 32;
  const isKnee = floor === 4;
  const isCliff = floor === 6;
  const blocksNeeded = Math.ceil(demand / 4);

  const contFillPct = animateZero ? 0 : Math.min(100, (demand / 48) * 100);
  const contCapPct = (36 / 48) * 100;

  return (
    <div className={styles.stage}>
      <div className={styles.stageTop}>
        <div className={styles.segmented} role="group" aria-label="Guarantee floor selector">
          {([
            { v: 0, label: "0 kWh" },
            { v: 2, label: "2 kWh" },
            { v: 4, label: "4 kWh Knee" },
            { v: 6, label: "6 kWh Packing Cliff" },
            { v: 8, label: "8 kWh" },
          ] as const).map((opt) => (
            <button
              key={opt.v}
              type="button"
              className={styles.segmentedBtn}
              aria-pressed={floor === opt.v}
              onClick={() => setFloor(opt.v)}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <span className={`${styles.paneVerdict} ${isKnee ? styles.emerald : !discreteFits ? styles.crimson : styles.cyan}`}>
          {isKnee
            ? "OPTIMAL KNEE (24 kWh <= 32 kWh)"
            : isCliff
            ? "PROVEN INFEASIBLE (32 kWh discrete < 36 kWh continuous)"
            : discreteFits
            ? `FEASIBLE (${demand} <= 32 kWh)`
            : `PROVEN INFEASIBLE (${demand} > 32 kWh)`}
        </span>
      </div>

      <div className={styles.stageBody}>
        <div className={styles.splitCols}>
          <div>
            <div className={styles.paneHead}>
              <span className={styles.paneTitle}>Naive Continuous Math</span>
              <span className={`${styles.paneVerdict} ${continuousFits ? styles.emerald : styles.crimson}`}>
                {continuousFits ? "Continuous fit: YES" : "Continuous fit: NO"}
              </span>
            </div>

            <div className={styles.statValue}>18 kW x 2 h = 36 kWh</div>
            <p className={styles.statSub}>
              6 bays x {floor} kWh = {demand} kWh requested
            </p>

            <div className={styles.contTrack}>
              <div
                className={styles.contFill}
                style={{
                  width: `${contFillPct}%`,
                  backgroundColor: continuousFits ? "#22c55e" : "#ef4444",
                  color: continuousFits ? "#02130a" : "#ffffff",
                }}
              >
                {demand} kWh
              </div>
              <div className={styles.contMarker} style={{ left: `${contCapPct}%` }} />
            </div>

            <div className={styles.axisLabels}>
              <span>0 kWh</span>
              <span>36 kWh limit</span>
              <span>48 kWh</span>
            </div>
          </div>

          <div className={styles.paneDivider}>
            <div className={styles.paneHead}>
              <span className={styles.paneTitle}>Discrete 8 kW Blocks (20 kW Slots)</span>
              <span className={`${styles.paneVerdict} ${discreteFits ? styles.emerald : styles.crimson}`}>
                16 kW x 2 h = 32 kWh max
              </span>
            </div>

            <div className={styles.packGrid}>
              {[0, 1, 2, 3].map((slotIdx) => {
                const aUsed = !animateZero && slotIdx * 2 < blocksNeeded;
                const bUsed = !animateZero && slotIdx * 2 + 1 < blocksNeeded;
                return (
                  <div key={slotIdx} className={styles.packCol}>
                    <div className={`${styles.packBlock} ${styles.packLights}`}>
                      <span>Lights</span>
                      <span>2 kW</span>
                    </div>
                    <div className={`${styles.packBlock} ${aUsed ? (isKnee ? styles.packEmerald : styles.packCyan) : styles.packEmpty}`}>
                      <span>{aUsed ? `B${slotIdx * 2 + 1}` : "—"}</span>
                      <span>8 kW</span>
                    </div>
                    <div className={`${styles.packBlock} ${bUsed ? (isKnee ? styles.packEmerald : styles.packCyan) : styles.packEmpty}`}>
                      <span>{bUsed ? (slotIdx * 2 + 1 < 6 ? `B${slotIdx * 2 + 2}` : "Ov") : "—"}</span>
                      <span>8 kW</span>
                    </div>
                    <div className={`${styles.packBlock} ${styles.packGap}`}>
                      <span>Gap</span>
                      <span>2 kW</span>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className={styles.cliffNote}>
              <span>
                {isCliff
                  ? "Bay 6 collides with the 32 kWh discrete ceiling (2 kW gaps cannot fit an 8 kW charger)."
                  : isKnee
                  ? "All 6 bays lock in 4.0 kWh (24 <= 32 kWh) with 8 kWh slack remaining."
                  : floor === 8
                  ? "48 kWh exceeds the 32 kWh discrete packing ceiling."
                  : `${demand} kWh fits within 32 kWh discrete capacity.`}
              </span>
              <strong className={discreteFits ? styles.emerald : styles.crimson}>
                {discreteFits ? (isKnee ? "OPTIMAL KNEE" : "FEASIBLE") : "INFEASIBLE"}
              </strong>
            </div>
          </div>
        </div>
      </div>

      <div className={styles.stageFoot}>
        <span>20 kW slot = 2 kW Lights + 8 kW Bay A + 8 kW Bay B + 2 kW Stranded Gap</span>
        <span>0-2h Guarantee Window</span>
      </div>
    </div>
  );
}

/* ---------------- SCENE 3 ---------------- */
function Scene3TodShift({ replayKey }: { replayKey: number }) {
  const [mode, setMode] = useState<Scene3Mode>("carbon");

  useEffect(() => {
    if (replayKey === 0) return;
    const t1 = window.setTimeout(() => setMode("carbon"), 0);
    const t2 = window.setTimeout(() => setMode("balanced"), 460);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [replayKey]);

  const animCost = useAnimatedNumber(mode === "balanced" ? 324.8 : 347.2);
  const animCo2 = useAnimatedNumber(mode === "balanced" ? 3.344 : 3.312);
  const activeCol = mode === "balanced" ? 9 : 6;
  const isBalanced = mode === "balanced";

  return (
    <div className={styles.stage}>
      <div className={styles.stageTop}>
        <div className={styles.segmented} role="group" aria-label="Objective mode selector">
          <button
            type="button"
            className={styles.segmentedBtn}
            aria-pressed={!isBalanced}
            onClick={() => setMode("carbon")}
          >
            Minimize CO2
          </button>
          <button
            type="button"
            className={styles.segmentedBtn}
            aria-pressed={isBalanced}
            onClick={() => setMode("balanced")}
          >
            Balanced CO2 + ₹
          </button>
        </div>

        <span className={`${styles.paneVerdict} ${isBalanced ? styles.emerald : styles.amber}`}>
          {isBalanced ? "Shifted to 10:00 Solar (₹5.60/kWh)" : "Parked at 08:30 Peak (₹8.40/kWh)"}
        </span>
      </div>

      <div className={styles.stageBody}>
        <div className={styles.statStrip}>
          <div className={styles.statItem}>
            <span className={styles.statLabel}>Tariff Cost</span>
            <strong className={`${styles.statValue} ${isBalanced ? styles.emerald : styles.amber}`}>
              ₹{animCost.toFixed(2)}
            </strong>
            <span className={styles.statSub}>
              {isBalanced ? "-₹22.40 vs Carbon | -₹67.20 vs ASAP" : "₹347.20 baseline"}
            </span>
          </div>

          <div className={styles.statItem}>
            <span className={styles.statLabel}>Grid CO2</span>
            <strong className={styles.statValue}>{animCo2.toFixed(3)} kg</strong>
            <span className={styles.statSub}>
              {isBalanced ? "+32 g CO2 (+0.97%)" : "Minimum CO2"}
            </span>
          </div>

          <div className={styles.statItem}>
            <span className={styles.statLabel}>Flex Block (8 kWh)</span>
            <strong className={`${styles.statValue} ${isBalanced ? styles.emerald : styles.amber}`}>
              {isBalanced ? "10:00 IST" : "08:30 IST"}
            </strong>
            <span className={styles.statSub}>
              {isBalanced ? "Solar band · ₹5.60/kWh" : "Morning Peak · ₹8.40/kWh"}
            </span>
          </div>

          <div className={styles.statItem}>
            <span className={styles.statLabel}>Tariff Arbitrage</span>
            <strong className={styles.statValue}>₹2.80 / kWh</strong>
            <span className={styles.statSub}>-6.5% bill for +32 g CO2</span>
          </div>
        </div>

        <div className={styles.todGrid}>
          <div
            className={styles.todFlexOverlay}
            style={{
              transform: `translateX(calc(${activeCol * 100}% + ${activeCol * 0.35}rem))`,
            }}
          >
            <div
              className={styles.todFlexBlock}
              style={{
                backgroundColor: mode === "balanced" ? "#22c55e" : "#f59e0b",
                color: "#050505",
              }}
            >
              <span>8 kWh</span>
              <span>{mode === "balanced" ? "10:00" : "08:30"}</span>
            </div>
          </div>

          {TOD_SLOTS.map((slot, idx) => {
            const bandColor =
              slot.band === "night" ? "#64748b" : slot.band === "peak" ? "#f59e0b" : "#22c55e";
            return (
              <div key={slot.time} className={styles.todCol}>
                <div className={styles.todWell}>
                  {idx === 6 && mode === "balanced" && <div className={styles.todGhost}>-₹22.40</div>}
                  {slot.fixedLoad && <div className={styles.todFixed}>8 kWh</div>}
                </div>
                <div className={styles.todBand} style={{ backgroundColor: bandColor }} />
                <span className={styles.todTime}>{slot.time}</span>
                <span className={styles.todRate}>{slot.rate}</span>
              </div>
            );
          })}
        </div>
      </div>

      <div className={styles.stageFoot}>
        <span>Audited NESO Dec 1, 2026 + MPERC FY 2026-27 HT ToD reference</span>
        <span>Night ₹7.00 · Morning Peak ₹8.40 · Solar ₹5.60</span>
      </div>
    </div>
  );
}

/* ---------------- SCENE 4 ---------------- */
function Scene4Recovery({ replayKey }: { replayKey: number }) {
  const [step, setStep] = useState<Scene4Step>(1);
  const [autoRunning, setAutoRunning] = useState(false);

  const startSequence = useCallback(() => {
    setStep(1);
    setAutoRunning(true);
  }, []);

  useEffect(() => {
    if (replayKey === 0) return;
    const t = window.setTimeout(() => startSequence(), 0);
    return () => window.clearTimeout(t);
  }, [replayKey, startSequence]);

  useEffect(() => {
    if (!autoRunning) return;
    if (step === 1) {
      const t = window.setTimeout(() => setStep(2), 1250);
      return () => window.clearTimeout(t);
    }
    if (step === 2) {
      const t = window.setTimeout(() => {
        setStep(3);
        setAutoRunning(false);
      }, 1450);
      return () => window.clearTimeout(t);
    }
    return undefined;
  }, [autoRunning, step]);

  const frozenBays: ReadonlyArray<{ bay: string; slotIdx: number }> = [
    { bay: "Bay 3", slotIdx: 1 },
    { bay: "Bay 4", slotIdx: 2 },
    { bay: "Bay 5", slotIdx: 2 },
    { bay: "Bay 6", slotIdx: 3 },
  ];

  const bay1Col = step === 3 ? 1 : 0;
  const cursorLeft = step === 1 ? "0%" : "25.5%";

  return (
    <div className={styles.stage}>
      <div className={styles.stageTop}>
        <div className={styles.segmented} role="group" aria-label="Disruption recovery step">
          {([
            { id: 1, label: "1. Plan v1" },
            { id: 2, label: "2. Bay 1 Misses Slot 0" },
            { id: 3, label: "3. Plan v2 Rescued" },
          ] as const).map((s) => (
            <button
              key={s.id}
              type="button"
              className={styles.segmentedBtn}
              aria-pressed={step === s.id}
              onClick={() => {
                setAutoRunning(false);
                setStep(s.id);
              }}
            >
              {s.label}
            </button>
          ))}
        </div>

        <button type="button" className={styles.quietBtn} onClick={startSequence}>
          Replay Disruption
        </button>
      </div>

      <div className={styles.stageBody}>
        <div className={styles.statStrip}>
          <div className={styles.statItem}>
            <span className={styles.statLabel}>Feeder Meter</span>
            <strong className={`${styles.statValue} ${styles.emerald}`}>18.0 kW</strong>
            <span className={styles.statSub}>Strictly below 20 kW cap</span>
          </div>
          <div className={styles.statItem}>
            <span className={styles.statLabel}>Bay 1 Status</span>
            <strong className={`${styles.statValue} ${step === 2 ? styles.crimson : styles.emerald}`}>
              {step === 1 ? "Slot 0" : step === 2 ? "Missed" : "Rescued"}
            </strong>
            <span className={styles.statSub}>{step === 3 ? "Slides into Slot 1" : "4.0 kWh by Hour 2"}</span>
          </div>
          <div className={styles.statItem}>
            <span className={styles.statLabel}>Committed Bays</span>
            <strong className={styles.statValue}>4 / 4</strong>
            <span className={styles.statSub}>FROZEN — ZERO CHURN</span>
          </div>
          <div className={styles.statItem}>
            <span className={styles.statLabel}>Slot 0</span>
            <strong className={styles.statValue}>{step === 1 ? "Planned" : "Bay 2 Done"}</strong>
            <span className={styles.statSub}>Completed</span>
          </div>
        </div>

        <div className={styles.recoveryHead}>
          <span>Bay</span>
          <span>Slot 0 · 05:30</span>
          <span>Slot 1 · 06:00</span>
          <span>Slot 2 · 06:30</span>
          <span>Slot 3 · 07:00</span>
        </div>

        <div className={styles.recoveryRows}>
          <div className={styles.recoveryRow}>
            <span className={styles.recoveryBay}>Bay 1</span>
            <div className={styles.recoveryTrack}>
              <div className={styles.timeCursor} style={{ left: cursorLeft }}>
                <span className={styles.timeCursorLabel}>{step === 1 ? "05:30" : "06:00"}</span>
              </div>
              <div
                className={styles.recoveryBlock}
                style={{
                  transform: `translateX(calc(${bay1Col * 100}% + ${bay1Col * 0.5}rem))`,
                  backgroundColor: step === 1 ? "rgba(56, 189, 248, 0.25)" : step === 2 ? "#ef4444" : "#22c55e",
                  color: step === 1 ? "#bae6fd" : "#050505",
                }}
              >
                {step === 1 ? "4.0 kWh" : step === 2 ? "MISSED" : "RESCUED"}
              </div>
            </div>
          </div>

          <div className={styles.recoveryRow}>
            <span className={styles.recoveryBay}>Bay 2</span>
            {[0, 1, 2, 3].map((slot) =>
              slot === 0 ? (
                <div
                  key={slot}
                  className={styles.recoveryBlock}
                  style={{
                    backgroundColor: step === 1 ? "rgba(56, 189, 248, 0.25)" : "rgba(34, 197, 94, 0.22)",
                    color: step === 1 ? "#bae6fd" : "#86efac",
                  }}
                >
                  {step === 1 ? "4.0 kWh" : "COMPLETED"}
                </div>
              ) : (
                <div key={slot} className={styles.recoverySlotBg} />
              )
            )}
          </div>

          {frozenBays.map(({ bay, slotIdx }) => (
            <div key={bay} className={styles.recoveryRow}>
              <span className={styles.recoveryBay}>{bay}</span>
              {[0, 1, 2, 3].map((slot) =>
                slot === slotIdx ? (
                  <div
                    key={slot}
                    className={styles.recoveryBlock}
                    style={{
                      backgroundColor: step === 1 ? "rgba(56, 189, 248, 0.25)" : "rgba(34, 197, 94, 0.14)",
                      color: step === 1 ? "#bae6fd" : "#bbf7d0",
                    }}
                  >
                    {step >= 2 && <LockIcon />}
                    <span>{step === 1 ? "4.0 kWh" : "FROZEN"}</span>
                  </div>
                ) : (
                  <div key={slot} className={styles.recoverySlotBg} />
                )
              )}
            </div>
          ))}
        </div>
      </div>

      <div className={styles.stageFoot}>
        <span>Already-committed bays stay locked (ZERO CHURN)</span>
        <span>Slot 1 Plan v2: 2 kW lights + Bay 1 (8 kW) + Bay 3 (8 kW) = 18 kW SAFE</span>
      </div>
    </div>
  );
}

/* ---------------- SCENE 5 ---------------- */
const HOSTEL_SLOTS: Record<
  Scene5Mode,
  ReadonlyArray<{ time: string; lights: number; ev: number; geysers: number; pump: number; laundry: number }>
> = {
  independent: [
    { time: "06:00", lights: 3, ev: 16, geysers: 6, pump: 4, laundry: 2 },
    { time: "06:30", lights: 3, ev: 16, geysers: 6, pump: 4, laundry: 2 },
    { time: "07:00", lights: 3, ev: 8, geysers: 3, pump: 0, laundry: 0 },
    { time: "07:30", lights: 3, ev: 8, geysers: 3, pump: 0, laundry: 0 },
  ],
  coordinated: [
    { time: "06:00", lights: 3, ev: 16, geysers: 6, pump: 0, laundry: 0 },
    { time: "06:30", lights: 3, ev: 16, geysers: 0, pump: 4, laundry: 2 },
    { time: "07:00", lights: 3, ev: 8, geysers: 6, pump: 4, laundry: 0 },
    { time: "07:30", lights: 3, ev: 8, geysers: 3, pump: 0, laundry: 2 },
  ],
};

function Scene5HostelMixed({ replayKey }: { replayKey: number }) {
  const [mode, setMode] = useState<Scene5Mode>("independent");
  const animateZero = useReplayPulse(replayKey, true);

  const coordinated = mode === "coordinated";
  const slots = HOSTEL_SLOTS[mode];
  const scaleMax = 34;
  const capBottomPct = (25 / scaleMax) * 100;

  const g1 = coordinated ? 45.13 : 42.4;
  const g2 = coordinated ? 45.04 : 61.8;
  const tempPct = (t: number) => Math.max(6, Math.min(94, ((t - 40) / 25) * 100));

  return (
    <div className={styles.stage}>
      <div className={styles.stageTop}>
        <div className={styles.segmented} role="group" aria-label="Hostel feeder mode">
          <button
            type="button"
            className={styles.segmentedBtn}
            aria-pressed={!coordinated}
            onClick={() => setMode("independent")}
          >
            Independent (31 kW Overload)
          </button>
          <button
            type="button"
            className={styles.segmentedBtn}
            aria-pressed={coordinated}
            onClick={() => setMode("coordinated")}
          >
            Heliotrope Coordinated (25 kW Safe)
          </button>
        </div>

        <span className={`${styles.paneVerdict} ${coordinated ? styles.emerald : styles.crimson}`}>
          {coordinated ? "25.0 kW SAFE · 0 min overload" : "31.0 kW OVERLOAD · 60 min over limit"}
        </span>
      </div>

      <div className={styles.stageBody}>
        <div className={styles.hostelSplit}>
          <div>
            <div className={styles.paneHead}>
              <span className={styles.paneTitle}>Stacked Mixed Loads (25 kW Cap)</span>
              <span className={styles.statSub}>{coordinated ? "Peak 25.0 kW" : "Peak 31.0 kW"}</span>
            </div>

            <div className={styles.stackChart}>
              {[0, 15, 25, 31].map((tick) => (
                <span key={tick} className={styles.yTick} style={{ bottom: `${(tick / scaleMax) * 100}%` }}>
                  {tick}
                </span>
              ))}
              <div className={styles.capDashed} style={{ bottom: `${capBottomPct}%` }}>
                <span className={styles.capDashedTag}>25 kW cap</span>
              </div>

              {slots.map((slot) => {
                const total = slot.lights + slot.ev + slot.geysers + slot.pump + slot.laundry;
                const over = total > 25;
                const h = (kw: number) => (animateZero || kw === 0 ? "0%" : `${(kw / scaleMax) * 100}%`);
                return (
                  <div key={slot.time} className={styles.stackCol}>
                    <div className={`${styles.stackVal} ${over ? styles.crimson : styles.emerald}`}>
                      {total.toFixed(0)} kW
                    </div>
                    <div className={styles.stackInner}>
                      <div className={styles.stackSeg} style={{ height: h(slot.lights), backgroundColor: "#52525b" }}>
                        {slot.lights}
                      </div>
                      <div
                        className={styles.stackSeg}
                        style={{
                          height: h(slot.ev),
                          backgroundColor: over ? "#ef4444" : "#38bdf8",
                          color: over ? "#ffffff" : "#031520",
                        }}
                      >
                        {slot.ev > 0 ? `EV ${slot.ev}` : ""}
                      </div>
                      <div
                        className={styles.stackSeg}
                        style={{ height: h(slot.geysers), backgroundColor: "#f59e0b", color: "#1b1002" }}
                      >
                        {slot.geysers > 0 ? `G ${slot.geysers}` : ""}
                      </div>
                      <div className={styles.stackSeg} style={{ height: h(slot.pump), backgroundColor: "#a855f7" }}>
                        {slot.pump > 0 ? `P ${slot.pump}` : ""}
                      </div>
                      <div
                        className={styles.stackSeg}
                        style={{ height: h(slot.laundry), backgroundColor: "#22c55e", color: "#02130a" }}
                      >
                        {slot.laundry > 0 ? `L ${slot.laundry}` : ""}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className={styles.stackTimes}>
              {slots.map((s) => (
                <span key={s.time}>{s.time}</span>
              ))}
            </div>

            <div className={styles.legendRow}>
              <span className={styles.legendItem}>
                <i className={styles.swatch} style={{ background: "#52525b" }} /> Lights 3 kW
              </span>
              <span className={styles.legendItem}>
                <i className={styles.swatch} style={{ background: "#38bdf8" }} /> 2x EV 16 kW
              </span>
              <span className={styles.legendItem}>
                <i className={styles.swatch} style={{ background: "#f59e0b" }} /> 2x Geyser 6 kW
              </span>
              <span className={styles.legendItem}>
                <i className={styles.swatch} style={{ background: "#a855f7" }} /> Pump 4 kW
              </span>
              <span className={styles.legendItem}>
                <i className={styles.swatch} style={{ background: "#22c55e" }} /> Laundry 2 kW
              </span>
            </div>
          </div>

          <div className={styles.paneDivider}>
            <div className={styles.paneHead}>
              <span className={styles.paneTitle}>Hostel Geysers</span>
              <span className={`${styles.paneVerdict} ${coordinated ? styles.emerald : styles.crimson}`}>
                [45°C, 60°C]
              </span>
            </div>

            <div className={styles.thermoPair}>
              {[
                { name: "Geyser 1", t: g1 },
                { name: "Geyser 2", t: g2 },
              ].map((g) => {
                const ok = g.t >= 45 && g.t <= 60;
                return (
                  <div key={g.name} className={styles.thermoCol}>
                    <span className={styles.statLabel}>{g.name}</span>
                    <div className={styles.thermoTube}>
                      <div className={styles.thermoBand} style={{ bottom: "20%", height: "60%" }} />
                      <div
                        className={styles.thermoFill}
                        style={{
                          height: `${animateZero ? 10 : tempPct(g.t)}%`,
                          backgroundColor: ok ? "#22c55e" : "#ef4444",
                        }}
                      />
                    </div>
                    <span className={`${styles.thermoNum} ${ok ? styles.emerald : styles.crimson}`}>
                      {g.t.toFixed(2)}°C
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      <div className={styles.stageFoot}>
        <span>Coordinated thermal band holds 45.00-45.13°C</span>
        <span>EV + Thermal + Atomic + Fixed under 25 kW</span>
      </div>
    </div>
  );
}

const SCENE_COPY: Record<SceneId, { tag: string; title: string; lead: string }> = {
  1: {
    tag: "01 / 05",
    title: "Four modes on one 20 kW feeder.",
    lead: "Independent charging trips at 50 kW. Heliotrope delivers 4.0 kWh to every bay at 18 kW safe.",
  },
  2: {
    tag: "02 / 05",
    title: "Why 6 kWh fails even when 36 <= 36.",
    lead: "Two 8 kW chargers plus 2 kW lights leave a 2 kW stranded gap per slot, capping usable 0-2h capacity at 32 kWh.",
  },
  3: {
    tag: "03 / 05",
    title: "MPERC ToD balanced shift: -₹22.40 for +32 g CO2.",
    lead: "Moving one 8 kWh flex block from 08:30 Morning Peak (₹8.40) to 10:00 Solar (₹5.60) trims tariff cost by 6.5%.",
  },
  4: {
    tag: "04 / 05",
    title: "Commitment-frozen missed-start recovery.",
    lead: "When Bay 1 misses Slot 0, already-committed bays freeze with zero churn while Bay 1 slides into Slot 1 at 18 kW safe.",
  },
  5: {
    tag: "05 / 05",
    title: "Unified campus hostel mixed feeder.",
    lead: "EVs, thermal geysers, water pump, and laundry un-stack from 31 kW overload to 25 kW safe inside [45°C, 60°C].",
  },
};

export default function PitchVisuals() {
  const [scene, setScene] = useState<SceneId>(1);
  const [replayCounts, setReplayCounts] = useState<Record<SceneId, number>>({
    1: 0,
    2: 0,
    3: 0,
    4: 0,
    5: 0,
  });

  const triggerReplay = useCallback(() => {
    setReplayCounts((prev) => ({ ...prev, [scene]: prev[scene] + 1 }));
  }, [scene]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target;
      if (
        target instanceof HTMLElement &&
        (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT")
      ) {
        return;
      }

      if (e.key === "ArrowRight") {
        e.preventDefault();
        setScene((prev) => (prev < 5 ? ((prev + 1) as SceneId) : 5));
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        setScene((prev) => (prev > 1 ? ((prev - 1) as SceneId) : 1));
      } else if (e.code === "Space") {
        e.preventDefault();
        triggerReplay();
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [triggerReplay]);

  const copy = SCENE_COPY[scene];

  return (
    <div className={styles.shell}>
      <div className={styles.gridBg} />

      <div className={styles.workspace}>
        <header className={styles.topBar}>
          <span className={styles.brand}>Heliotrope</span>

          <nav className={styles.sceneNav} aria-label="Presentation scenes">
            {SCENES.map((item) => (
              <button
                key={item.id}
                type="button"
                className={styles.sceneBtn}
                aria-pressed={scene === item.id}
                onClick={() => setScene(item.id)}
              >
                <span className={styles.sceneNum}>{item.id}</span>
                <span className={styles.sceneName}>{item.name}</span>
              </button>
            ))}
          </nav>

          <Link href="/dashboard/coordinator?source=india" className={styles.coordLink}>
            <span>Open Live Coordinator</span>
            <ArrowRightIcon />
          </Link>
        </header>

        <section className={styles.slideHeader}>
          <span className={styles.slideIndex}>{copy.tag}</span>
          <h1>{copy.title}</h1>
          <p className={styles.slideLead}>{copy.lead}</p>
        </section>

        <main>
          {scene === 1 && <Scene1Feeder replayKey={replayCounts[1]} />}
          {scene === 2 && <Scene2PackingCliff replayKey={replayCounts[2]} />}
          {scene === 3 && <Scene3TodShift replayKey={replayCounts[3]} />}
          {scene === 4 && <Scene4Recovery replayKey={replayCounts[4]} />}
          {scene === 5 && <Scene5HostelMixed replayKey={replayCounts[5]} />}
        </main>
      </div>
    </div>
  );
}
