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

const SCENES: ReadonlyArray<{ id: SceneId; short: string }> = [
  { id: 1, short: "4-Mode Feeder" },
  { id: 2, short: "Packing Cliff" },
  { id: 3, short: "ToD Shift" },
  { id: 4, short: "Frozen Recovery" },
  { id: 5, short: "Hostel Mixed" },
];

const SCENE1_MODES: ReadonlyArray<{ id: Scene1Mode; label: string }> = [
  { id: "independent", label: "1. Independent Green" },
  { id: "asap", label: "2. Centralized ASAP" },
  { id: "carbon", label: "3. Pure Carbon" },
  { id: "heliotrope", label: "4. Heliotrope Guarantee" },
];

const SCENE1_DATA: Record<
  Scene1Mode,
  {
    pipeTotalKw: number;
    pipeEvKw: number;
    activeWires: number[];
    overload: boolean;
    pipeBadge: string;
    headroomNote: string;
    baysKwh: number[];
    baysStatus: string[];
    readyCount: string;
    strandedLabel: string;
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
    pipeBadge: "50 kW · 60 min OVERLOAD — BREAKER TRIPS",
    headroomNote: "+30 kW OVER 20 kW CAP",
    baysKwh: [0, 0, 0, 0, 0, 0],
    baysStatus: Array(6).fill("BREAKER TRIPPED"),
    readyCount: "0 / 6",
    strandedLabel: "Breaker trips at t=0",
    co2Label: "0 kWh Delivered",
    co2Sub: "Feeder offline (trip)",
    costLabel: "Trip Fault",
    costSub: "6/6 unserved",
  },
  asap: {
    pipeTotalKw: 18,
    pipeEvKw: 16,
    activeWires: [1, 2],
    overload: false,
    pipeBadge: "18 kW SAFE · 20 kW CAP",
    headroomNote: "2 kW remaining margin",
    baysKwh: [8.0, 8.0, 8.0, 8.0, 0, 0],
    baysStatus: ["FULL 8.0 kWh", "FULL 8.0 kWh", "FULL 8.0 kWh", "FULL 8.0 kWh", "STRANDED 0 kWh", "STRANDED 0 kWh"],
    readyCount: "4 / 6",
    strandedLabel: "2/6 stranded",
    co2Label: "34.384 kg CO2",
    co2Sub: "Baseline dispatch",
    costLabel: "₹392.00",
    costSub: "Baseline MPERC ToD",
  },
  carbon: {
    pipeTotalKw: 18,
    pipeEvKw: 16,
    activeWires: [],
    overload: false,
    pipeBadge: "18 kW SAFE · DEFERRED TO SOLAR",
    headroomNote: "All 0-2h bays deferred",
    baysKwh: [0, 0, 0, 0, 0, 0],
    baysStatus: Array(6).fill("STRANDED 0 kWh"),
    readyCount: "0 / 6",
    strandedLabel: "6/6 stranded at Hour 2",
    co2Label: "26.992 kg CO2",
    co2Sub: "-21.5% CO2 vs ASAP",
    costLabel: "₹291.20",
    costSub: "-25.7% ₹ vs ASAP",
  },
  heliotrope: {
    pipeTotalKw: 18,
    pipeEvKw: 16,
    activeWires: [3, 4],
    overload: false,
    pipeBadge: "18 kW SAFE · 32 kW HEADROOM FREED",
    headroomNote: "32 kW headroom freed vs Independent",
    baysKwh: [4.0, 4.0, 4.0, 4.0, 4.0, 4.0],
    baysStatus: Array(6).fill("READY 4.0 kWh"),
    readyCount: "6 / 6",
    strandedLabel: "0/6 stranded · Floor met",
    co2Label: "30.120 kg CO2",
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

function useAnimatedNumber(target: number, durationMs = 520): number {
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
      if (t < 1) {
        frameId = requestAnimationFrame(tick);
      }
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
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="4" y="11" width="16" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </svg>
  );
}

function ArrowRightIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M5 12h14" />
      <path d="m13 6 6 6-6 6" />
    </svg>
  );
}

/* ---------------- SCENE 1 ---------------- */
function Scene1Feeder({ replayKey }: { replayKey: number }) {
  const [mode, setMode] = useState<Scene1Mode>("heliotrope");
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
    }, 3400);
    return () => window.clearInterval(timer);
  }, [storyPlaying]);

  const startStory = () => {
    setMode("independent");
    setStoryPlaying(true);
  };

  const data = SCENE1_DATA[mode];
  const scaleMax = 52;
  const lightsWidthPct = (2 / scaleMax) * 100;
  const evWidthPct = animateZero ? 0 : (data.pipeEvKw / scaleMax) * 100;
  const capPct = (20 / scaleMax) * 100;

  return (
    <div>
      <div className={styles.controlsRow}>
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
          className={`${styles.actionBtn} ${storyPlaying ? styles.actionBtnActive : ""}`}
          onClick={storyPlaying ? () => setStoryPlaying(false) : startStory}
        >
          {storyPlaying ? "Pause Story" : "Play Story"}
        </button>
      </div>

      <div className={styles.kpiStrip}>
        <div className={`${styles.kpiCard} ${data.overload ? styles.kpiCardCrimson : styles.kpiCardEmerald}`}>
          <span className={styles.kpiLabel}>Transformer Load (20 kW Cap)</span>
          <strong className={`${styles.kpiValue} ${data.overload ? styles.textCrimson : styles.textEmerald}`}>
            {data.pipeTotalKw}.0 kW
          </strong>
          <span className={styles.kpiSub}>{data.headroomNote}</span>
        </div>

        <div
          className={`${styles.kpiCard} ${
            mode === "heliotrope" ? styles.kpiCardEmerald : styles.kpiCardCrimson
          }`}
        >
          <span className={styles.kpiLabel}>Hour-2 Ready Bays (&gt;= 4.0 kWh)</span>
          <strong
            className={`${styles.kpiValue} ${
              mode === "heliotrope" ? styles.textEmerald : styles.textCrimson
            }`}
          >
            {data.readyCount}
          </strong>
          <span className={styles.kpiSub}>{data.strandedLabel}</span>
        </div>

        <div className={`${styles.kpiCard} ${mode === "carbon" || mode === "heliotrope" ? styles.kpiCardCyan : ""}`}>
          <span className={styles.kpiLabel}>Grid Carbon (6h Horizon)</span>
          <strong className={styles.kpiValue}>{data.co2Label}</strong>
          <span className={styles.kpiSub}>{data.co2Sub}</span>
        </div>

        <div className={`${styles.kpiCard} ${mode === "heliotrope" ? styles.kpiCardEmerald : ""}`}>
          <span className={styles.kpiLabel}>MPERC ToD Tariff</span>
          <strong className={styles.kpiValue}>{data.costLabel}</strong>
          <span className={styles.kpiSub}>{data.costSub}</span>
        </div>
      </div>

      <section className={styles.panel}>
        <div className={styles.panelHead}>
          <h2 className={styles.panelTitle}>20 kW Shared Transformer Pipe + 6 EV Bays (8 kW each, 48 kWh total)</h2>
          <span
            className={`${styles.statusBadge} ${
              data.overload
                ? styles.badgeCrimson
                : mode === "heliotrope"
                ? styles.badgeEmerald
                : mode === "asap"
                ? styles.badgeAmber
                : styles.badgeCyan
            }`}
          >
            {data.pipeBadge}
          </span>
        </div>

        <div className={styles.pipeCard}>
          <div className={styles.pipeHeader}>
            <span className={styles.pipeMeta}>2 kW Fixed Lights + {data.pipeEvKw} kW Active EV Draw</span>
            <span className={styles.pipeMeta}>Scale: 0 to 50 kW</span>
          </div>
          <div className={styles.pipeTrack}>
            <div className={styles.pipeSegmentLights} style={{ width: `${lightsWidthPct}%` }}>
              2
            </div>
            <div
              className={`${styles.pipeSegmentEv} ${
                data.overload
                  ? styles.pipeEvOverload
                  : data.activeWires.length === 0
                  ? styles.pipeEvIdle
                  : styles.pipeEvSafe
              }`}
              style={{ left: `${lightsWidthPct}%`, width: `${evWidthPct}%` }}
            >
              {data.overload
                ? "48 kW EV (6 x 8 kW) — BREAKER TRIPS"
                : data.activeWires.length === 0
                ? "16 kW EV Cap Reserved (Deferred Past Hour 2)"
                : "16 kW EV (2 x 8 kW SAFE)"}
            </div>
            <div className={styles.pipeCapLine} style={{ left: `${capPct}%` }}>
              <span className={styles.pipeCapLabel}>20 kW CAP</span>
            </div>
          </div>
        </div>

        <svg className={styles.wireSvg} viewBox="0 0 1200 72" aria-hidden="true">
          <line x1="80" y1="8" x2="1120" y2="8" stroke="rgba(255,255,255,0.16)" strokeWidth="3" />
          {[1, 2, 3, 4, 5, 6].map((bay, idx) => {
            const targetX = 100 + idx * 200;
            const active = data.activeWires.includes(bay);
            const strokeColor = data.overload
              ? "#ef4444"
              : active
              ? mode === "heliotrope"
                ? "#22c55e"
                : "#38bdf8"
              : "rgba(255,255,255,0.12)";
            return (
              <g key={bay}>
                <path
                  d={`M 600 8 C 600 38, ${targetX} 30, ${targetX} 68`}
                  fill="none"
                  stroke={strokeColor}
                  strokeWidth={active ? 4 : 2}
                  className={active ? (data.overload ? styles.wireFlowCrimson : styles.wireFlow) : undefined}
                />
                <circle cx={targetX} cy="66" r={active ? 5 : 3.5} fill={strokeColor} />
              </g>
            );
          })}
        </svg>

        <div className={styles.bayGrid}>
          {data.baysKwh.map((kwh, idx) => {
            const bayNum = idx + 1;
            const isStranded =
              (mode === "asap" && idx >= 4) || mode === "carbon" || mode === "independent";
            const isReady = kwh >= 4.0;
            const fillPct = animateZero ? 0 : (kwh / 8.0) * 100;
            const fillColor = isReady ? (mode === "heliotrope" ? "#22c55e" : "#38bdf8") : "#ef4444";

            return (
              <div
                key={bayNum}
                className={`${styles.bayCard} ${
                  isReady ? styles.bayCardReady : isStranded ? styles.bayCardStranded : ""
                }`}
              >
                <div className={styles.bayTop}>
                  <span className={styles.bayName}>Bay {bayNum}</span>
                  <span className={styles.bayRate}>8 kW</span>
                </div>
                <div className={styles.batteryTrack}>
                  <div
                    className={styles.batteryFill}
                    style={{ width: `${fillPct}%`, backgroundColor: fillColor }}
                  />
                  <div className={styles.batteryFloorMark} title="4.0 kWh Hour-2 Guarantee Floor" />
                </div>
                <div className={styles.bayKwh}>{kwh.toFixed(1)} kWh</div>
                <div className={`${styles.bayState} ${isReady ? styles.textEmerald : styles.textCrimson}`}>
                  {data.baysStatus[idx]}
                </div>
              </div>
            );
          })}
        </div>

        <div className={styles.footnote}>
          <span>
            <strong>Provenance:</strong> India Western Grid (IN-WE), 2026-12-05 (05:30-11:30 IST) + MPERC FY 2026-27 HT ToD
          </span>
          <span>Dashed mark on bay bars = 4.0 kWh Hour-2 departure guarantee floor</span>
        </div>
      </section>
    </div>
  );
}

/* ---------------- SCENE 2 ---------------- */
function Scene2PackingCliff({ replayKey }: { replayKey: number }) {
  const [floor, setFloor] = useState<FloorOption>(6);
  const animateZero = useReplayPulse(`${replayKey}-${floor}`);

  const continuousDemand = 6 * floor;
  const continuousFits = continuousDemand <= 36;
  const discreteMax = 32;
  const discreteFits = continuousDemand <= discreteMax;
  const isKnee = floor === 4;
  const isCliff = floor === 6;

  // 8 discrete 4-kWh charger-slot blocks available across 4 x 30-min slots (2 bays/slot)
  const blocksNeeded = Math.ceil(continuousDemand / 4);
  const slots = [0, 1, 2, 3];

  const contFillPct = animateZero ? 0 : Math.min(100, (continuousDemand / 48) * 100);
  const contCapPct = (36 / 48) * 100;

  return (
    <div>
      <div className={styles.controlsRow}>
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

        <span
          className={`${styles.statusBadge} ${
            isKnee ? styles.badgeEmerald : !discreteFits ? styles.badgeCrimson : styles.badgeCyan
          }`}
        >
          {isKnee
            ? "OPTIMAL KNEE (24 kWh <= 32 kWh)"
            : isCliff
            ? "PROVEN INFEASIBLE (32 kWh discrete < 36 kWh continuous)"
            : discreteFits
            ? `FEASIBLE (${continuousDemand} kWh <= 32 kWh)`
            : `PROVEN INFEASIBLE (${continuousDemand} kWh > 32 kWh)`}
        </span>
      </div>

      <div className={styles.splitGrid}>
        {/* Left: Naive Continuous Math */}
        <section className={styles.panel}>
          <div className={styles.panelHead}>
            <h2 className={styles.panelTitle}>Naive Continuous Math (0-2h Window)</h2>
            <span className={`${styles.statusBadge} ${continuousFits ? styles.badgeEmerald : styles.badgeCrimson}`}>
              {continuousFits ? "Continuous fit: YES" : "Continuous fit: NO"}
            </span>
          </div>

          <div className={styles.continuousBox}>
            <div>
              <div className={styles.bigEq}>18 kW x 2 h = 36 kWh ceiling</div>
              <p className={styles.sceneLead}>
                6 bays x {floor} kWh floor = <strong>{continuousDemand} kWh</strong> requested before Hour 2.
              </p>
            </div>

            <div>
              <div className={styles.contBarTrack}>
                <div
                  className={styles.contBarFill}
                  style={{
                    width: `${contFillPct}%`,
                    backgroundColor: continuousFits ? "#22c55e" : "#ef4444",
                    color: continuousFits ? "#02130a" : "#ffffff",
                  }}
                >
                  {continuousDemand} kWh
                </div>
                <div className={styles.contCapMarker} style={{ left: `${contCapPct}%` }} />
              </div>
              <div className={styles.footnote}>
                <span>0 kWh</span>
                <span>
                  <strong>36 kWh Continuous Limit</strong>
                </span>
                <span>48 kWh</span>
              </div>
            </div>

            <div className={`${styles.cliffCollisionBox} ${continuousFits ? styles.cliffCollisionKnee : styles.cliffCollisionError}`}>
              <span className={styles.kpiLabel}>Continuous Verdict</span>
              <strong className={continuousFits ? styles.textEmerald : styles.textCrimson}>
                {continuousFits
                  ? `${continuousDemand} kWh <= 36 kWh (Looks Feasible)`
                  : `${continuousDemand} kWh > 36 kWh (Over Continuous Limit)`}
              </strong>
            </div>
          </div>
        </section>

        {/* Right: Discrete 8 kW Charger Blocks */}
        <section className={styles.panel}>
          <div className={styles.panelHead}>
            <h2 className={styles.panelTitle}>Discrete 8 kW Charger Packing (20 kW Slots)</h2>
            <span className={`${styles.statusBadge} ${discreteFits ? styles.badgeEmerald : styles.badgeCrimson}`}>
              16 kW x 2 h = 32 kWh Max Usable
            </span>
          </div>

          <div className={styles.slotPackGrid}>
            {slots.map((slotIdx) => {
              const blockAIdx = slotIdx * 2;
              const blockBIdx = slotIdx * 2 + 1;
              const aUsed = !animateZero && blockAIdx < blocksNeeded;
              const bUsed = !animateZero && blockBIdx < blocksNeeded;

              return (
                <div key={slotIdx} className={styles.slotPackCol}>
                  <div className={`${styles.packBlock} ${styles.packLights}`}>
                    <span>Lights</span>
                    <span>2 kW</span>
                  </div>
                  <div
                    className={`${styles.packBlock} ${
                      aUsed ? (isKnee ? styles.packBayKnee : styles.packBayActive) : styles.packBayEmpty
                    }`}
                  >
                    <span>{aUsed ? `Bay ${blockAIdx + 1}` : "Open"}</span>
                    <span>8 kW</span>
                  </div>
                  <div
                    className={`${styles.packBlock} ${
                      bUsed
                        ? isKnee
                          ? styles.packBayKnee
                          : styles.packBayActive
                        : styles.packBayEmpty
                    }`}
                  >
                    <span>{bUsed ? (blockBIdx < 6 ? `Bay ${blockBIdx + 1}` : "Split") : "Open"}</span>
                    <span>8 kW</span>
                  </div>
                  <div className={`${styles.packBlock} ${styles.packGap}`}>
                    <span>STRANDED GAP</span>
                    <span>2 kW</span>
                  </div>
                </div>
              );
            })}
          </div>

          <div
            key={`${floor}-${replayKey}`}
            className={`${styles.cliffCollisionBox} ${
              !discreteFits ? styles.cliffCollisionError : isKnee ? styles.cliffCollisionKnee : ""
            }`}
          >
            <div>
              <span className={styles.kpiLabel}>Discrete MILP Ceiling: 32 kWh (8 x 4 kWh blocks)</span>
              <div className={styles.kpiSub}>
                {isCliff
                  ? "6th bay collides with 32 kWh red ceiling (4 kWh unplaceable in 2 kW gaps)"
                  : floor === 8
                  ? "12 blocks (48 kWh) exceed the 8-block (32 kWh) physical feeder packing"
                  : isKnee
                  ? "All 6 bays lock in 4.0 kWh (24 kWh <= 32 kWh) with 8 kWh headroom for ToD/CO2"
                  : `${continuousDemand} kWh fits inside 32 kWh discrete ceiling`}
              </div>
            </div>
            <strong className={discreteFits ? styles.textEmerald : styles.textCrimson}>
              {discreteFits ? (isKnee ? "OPTIMAL KNEE" : "FEASIBLE") : "PROVEN INFEASIBLE"}
            </strong>
          </div>
        </section>
      </div>
    </div>
  );
}

/* ---------------- SCENE 3 ---------------- */
function Scene3TodShift({ replayKey }: { replayKey: number }) {
  const [mode, setMode] = useState<Scene3Mode>("balanced");

  useEffect(() => {
    if (replayKey === 0) return;
    const t1 = window.setTimeout(() => setMode("carbon"), 0);
    const t2 = window.setTimeout(() => setMode("balanced"), 480);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [replayKey]);

  const targetCost = mode === "balanced" ? 324.8 : 347.2;
  const targetCo2 = mode === "balanced" ? 3.344 : 3.312;
  const animCost = useAnimatedNumber(targetCost);
  const animCo2 = useAnimatedNumber(targetCo2);

  // Flex charging block sits at col 6 (08:30 IST Morning Peak) in Minimize CO2,
  // and slides cleanly to col 9 (10:00 IST Solar) in Balanced CO2 + Rs mode.
  const activeCol = mode === "balanced" ? 9 : 6;

  return (
    <div>
      <div className={styles.controlsRow}>
        <div className={styles.segmented} role="group" aria-label="Objective mode selector">
          <button
            type="button"
            className={styles.segmentedBtn}
            aria-pressed={mode === "carbon"}
            onClick={() => setMode("carbon")}
          >
            Minimize CO2
          </button>
          <button
            type="button"
            className={styles.segmentedBtn}
            aria-pressed={mode === "balanced"}
            onClick={() => setMode("balanced")}
          >
            Balanced CO2 + ₹
          </button>
        </div>

        <span className={`${styles.statusBadge} ${mode === "balanced" ? styles.badgeEmerald : styles.badgeAmber}`}>
          {mode === "balanced"
            ? "FLEX BLOCK SHIFTED: 08:30 PEAK -> 10:00 SOLAR"
            : "FLEX BLOCK PARKED IN 08:30 MORNING PEAK (₹8.40/kWh)"}
        </span>
      </div>

      <div className={styles.kpiStrip}>
        <div className={`${styles.kpiCard} ${mode === "balanced" ? styles.kpiCardEmerald : styles.kpiCardAmber}`}>
          <span className={styles.kpiLabel}>Total Tariff Cost</span>
          <strong className={`${styles.kpiValue} ${mode === "balanced" ? styles.textEmerald : styles.textAmber}`}>
            ₹{animCost.toFixed(2)}
          </strong>
          <span className={styles.kpiSub}>
            {mode === "balanced" ? "-₹22.40 vs Carbon | -₹67.20 vs ASAP" : "₹347.20 -> ₹324.80 when Balanced"}
          </span>
        </div>

        <div className={`${styles.kpiCard} ${styles.kpiCardCyan}`}>
          <span className={styles.kpiLabel}>Carbon Intensity Delta</span>
          <strong className={styles.kpiValue}>{animCo2.toFixed(3)} kg</strong>
          <span className={styles.kpiSub}>
            {mode === "balanced" ? "+32 g CO2 (+0.97%) traded for -₹22.40" : "Minimum CO2 baseline (3.312 kg)"}
          </span>
        </div>

        <div className={styles.kpiCard}>
          <span className={styles.kpiLabel}>Shifted Flex Energy</span>
          <strong className={styles.kpiValue}>8.0 kWh</strong>
          <span className={styles.kpiSub}>30-min slot (2 x 8 kW chargers)</span>
        </div>

        <div className={`${styles.kpiCard} ${styles.kpiCardEmerald}`}>
          <span className={styles.kpiLabel}>Tariff Arbitrage Spread</span>
          <strong className={`${styles.kpiValue} ${styles.textEmerald}`}>₹2.80 / kWh</strong>
          <span className={styles.kpiSub}>₹8.40 Peak -&gt; ₹5.60 Solar</span>
        </div>
      </div>

      <section className={styles.panel}>
        <div className={styles.panelHead}>
          <h2 className={styles.panelTitle}>MPERC HT ToD 30-Minute Dispatch Timeline (05:30 - 11:30 IST)</h2>
          <div className={styles.bandLegend}>
            <span className={styles.bandLegendItem}>
              <i className={styles.swatch} style={{ background: "#64748b" }} /> Night ₹7.00
            </span>
            <span className={styles.bandLegendItem}>
              <i className={styles.swatch} style={{ background: "#f59e0b" }} /> Morning Peak ₹8.40
            </span>
            <span className={styles.bandLegendItem}>
              <i className={styles.swatch} style={{ background: "#22c55e" }} /> Solar ₹5.60
            </span>
          </div>
        </div>

        <div className={styles.todStage}>
          <div className={styles.todGrid}>
            {/* Sliding flex charging block overlay */}
            <div
              className={styles.todFlexOverlay}
              style={{
                transform: `translateX(calc(${activeCol * 100}% + ${activeCol * 0.35}rem))`,
              }}
            >
              <div className={`${styles.todFlexPill} ${mode === "balanced" ? styles.todFlexSolar : styles.todFlexPeak}`}>
                <span>8 kWh FLEX</span>
                <span>{mode === "balanced" ? "₹5.60" : "₹8.40"}</span>
              </div>
            </div>

            {TOD_SLOTS.map((slot, idx) => {
              const bandColor =
                slot.band === "night" ? "#64748b" : slot.band === "peak" ? "#f59e0b" : "#22c55e";
              return (
                <div key={slot.time} className={styles.todSlotCol}>
                  <div className={styles.todBarWell}>
                    {idx === 6 && mode === "balanced" && (
                      <div className={styles.todGhostSlot}>
                        Moved
                        <br />
                        -₹22.40
                      </div>
                    )}
                    {slot.fixedLoad && <div className={styles.todFixedBlock}>8 kWh</div>}
                  </div>
                  <div className={styles.todBandBar} style={{ backgroundColor: bandColor }} />
                  <div className={styles.todSlotTime}>{slot.time}</div>
                  <div className={styles.todSlotRate}>{slot.rate}</div>
                </div>
              );
            })}
          </div>
        </div>

        <div className={styles.footnote}>
          <span>
            <strong>Provenance:</strong> Audited NESO Dec 1, 2026 + MPERC FY 2026-27 HT ToD reference
          </span>
          <span>
            Cost: ₹347.20 -&gt; ₹324.80 (-₹22.40 vs Carbon | -₹67.20 vs ASAP) · CO2: 3.312 -&gt; 3.344 kg (+32 g)
          </span>
        </div>
      </section>
    </div>
  );
}

/* ---------------- SCENE 4 ---------------- */
function Scene4Recovery({ replayKey }: { replayKey: number }) {
  const [step, setStep] = useState<Scene4Step>(3);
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
      const t = window.setTimeout(() => setStep(2), 1400);
      return () => window.clearTimeout(t);
    }
    if (step === 2) {
      const t = window.setTimeout(() => {
        setStep(3);
        setAutoRunning(false);
      }, 1600);
      return () => window.clearTimeout(t);
    }
    return undefined;
  }, [autoRunning, step]);

  // Cursor position across the 4 slot columns
  const cursorLeft = step === 1 ? "0%" : "25.5%";

  const frozenBays: ReadonlyArray<{ bay: string; slotIdx: number }> = [
    { bay: "Bay 3", slotIdx: 1 },
    { bay: "Bay 4", slotIdx: 2 },
    { bay: "Bay 5", slotIdx: 2 },
    { bay: "Bay 6", slotIdx: 3 },
  ];

  // Bay 1 moves smoothly from Slot 0 to Slot 1 in step 3
  const bay1Col = step === 3 ? 1 : 0;

  return (
    <div>
      <div className={styles.controlsRow}>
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

        <button type="button" className={styles.actionBtn} onClick={startSequence}>
          Replay Disruption
        </button>
      </div>

      <div className={styles.kpiStrip}>
        <div className={`${styles.kpiCard} ${styles.kpiCardEmerald}`}>
          <span className={styles.kpiLabel}>Feeder Meter</span>
          <strong className={`${styles.kpiValue} ${styles.textEmerald}`}>18.0 kW</strong>
          <span className={styles.kpiSub}>Strictly SAFE under 20 kW cap</span>
        </div>

        <div className={`${styles.kpiCard} ${step === 2 ? styles.kpiCardCrimson : styles.kpiCardEmerald}`}>
          <span className={styles.kpiLabel}>Bay 1 Recovery</span>
          <strong className={`${styles.kpiValue} ${step === 2 ? styles.textCrimson : styles.textEmerald}`}>
            {step === 1 ? "Slot 0 Planned" : step === 2 ? "Missed Slot 0" : "Slot 1 Rescued"}
          </strong>
          <span className={styles.kpiSub}>
            {step === 3 ? "4.0 kWh delivered before Hour 2" : "Target: 4.0 kWh by 07:30 IST"}
          </span>
        </div>

        <div className={`${styles.kpiCard} ${styles.kpiCardCyan}`}>
          <span className={styles.kpiLabel}>Committed Bays Frozen</span>
          <strong className={styles.kpiValue}>4 / 4</strong>
          <span className={styles.kpiSub}>ZERO CHURN across Bays 3-6</span>
        </div>

        <div className={styles.kpiCard}>
          <span className={styles.kpiLabel}>Slot 0 Completed</span>
          <strong className={styles.kpiValue}>{step === 1 ? "Pending" : "Bay 2 Done"}</strong>
          <span className={styles.kpiSub}>Past interval immutable</span>
        </div>
      </div>

      <section className={styles.panel}>
        <div className={styles.panelHead}>
          <h2 className={styles.panelTitle}>30-Min Rolling Commitment Grid (Hour 0-2 Guarantee Window)</h2>
          <span
            className={`${styles.statusBadge} ${
              step === 2 ? styles.badgeCrimson : styles.badgeEmerald
            }`}
          >
            {step === 1
              ? "PLAN v1: INITIAL COMMITMENTS"
              : step === 2
              ? "DISRUPTION: BAY 1 MISSED SLOT 0"
              : "PLAN v2: BAY 1 RESCUED IN SLOT 1 · 18 kW SAFE"}
          </span>
        </div>

        <div className={styles.recoveryStage}>
          <div className={styles.recoveryHeader}>
            <span className={styles.kpiLabel}>Bay / Slot</span>
            <div className={`${styles.recoveryColHead} ${step >= 2 ? styles.recoveryColPast : styles.recoveryColActive}`}>
              Slot 0 · 05:30
            </div>
            <div className={`${styles.recoveryColHead} ${step >= 2 ? styles.recoveryColActive : ""}`}>
              Slot 1 · 06:00
            </div>
            <div className={styles.recoveryColHead}>Slot 2 · 06:30</div>
            <div className={styles.recoveryColHead}>Slot 3 · 07:00</div>
          </div>

          <div className={styles.recoveryGridWrap}>
            {/* Bay 1 animated track */}
            <div className={styles.recoveryRow}>
              <span className={styles.recoveryBayLabel}>Bay 1 (8 kW)</span>
              <div className={styles.recoveryTrack}>
                <div
                  className={styles.timeCursor}
                  style={{ left: cursorLeft }}
                >
                  <span className={styles.timeCursorTag}>
                    {step === 1 ? "t = 05:30" : "t = 06:00 NOW"}
                  </span>
                </div>
                <div
                  className={`${styles.recoveryBlock} ${
                    step === 1
                      ? styles.blockPlanned
                      : step === 2
                      ? styles.blockMissed
                      : styles.blockRescued
                  }`}
                  style={{
                    transform: `translateX(calc(${bay1Col * 100}% + ${bay1Col * 0.5}rem))`,
                  }}
                >
                  {step === 1
                    ? "4.0 kWh"
                    : step === 2
                    ? "MISSED 0 kWh"
                    : "RESCUED 4.0 kWh"}
                </div>
              </div>
            </div>

            {/* Bay 2 */}
            <div className={styles.recoveryRow}>
              <span className={styles.recoveryBayLabel}>Bay 2 (8 kW)</span>
              {[0, 1, 2, 3].map((slot) =>
                slot === 0 ? (
                  <div
                    key={slot}
                    className={`${styles.recoveryBlock} ${
                      step === 1 ? styles.blockPlanned : styles.blockCompleted
                    }`}
                  >
                    {step === 1 ? "4.0 kWh" : "COMPLETED"}
                  </div>
                ) : (
                  <div key={slot} className={styles.recoveryCell} />
                )
              )}
            </div>

            {/* Bays 3-6 frozen */}
            {frozenBays.map(({ bay, slotIdx }) => (
              <div key={bay} className={styles.recoveryRow}>
                <span className={styles.recoveryBayLabel}>{bay} (8 kW)</span>
                {[0, 1, 2, 3].map((slot) =>
                  slot === slotIdx ? (
                    <div
                      key={slot}
                      className={`${styles.recoveryBlock} ${
                        step === 1 ? styles.blockPlanned : styles.blockFrozen
                      }`}
                    >
                      {step >= 2 && <LockIcon />}
                      <span>{step === 1 ? "4.0 kWh" : "FROZEN"}</span>
                    </div>
                  ) : (
                    <div key={slot} className={styles.recoveryCell} />
                  )
                )}
              </div>
            ))}
          </div>
        </div>

        <div className={styles.footnote}>
          <span>
            <strong>Invariant:</strong> Already-committed future bays (Bays 3-6) stay locked with ZERO CHURN
          </span>
          <span>Slot 1 total in Plan v2: 2 kW lights + Bay 1 (8 kW) + Bay 3 (8 kW) = 18 kW SAFE</span>
        </div>
      </section>
    </div>
  );
}

/* ---------------- SCENE 5 ---------------- */
interface HostelSlot {
  time: string;
  lights: number;
  ev: number;
  geysers: number;
  pump: number;
  laundry: number;
}

const HOSTEL_SLOTS: Record<Scene5Mode, ReadonlyArray<HostelSlot>> = {
  independent: [
    { time: "06:00", lights: 3, ev: 16, geysers: 6, pump: 4, laundry: 2 }, // 31 kW OVERLOAD
    { time: "06:30", lights: 3, ev: 16, geysers: 6, pump: 4, laundry: 2 }, // 31 kW OVERLOAD
    { time: "07:00", lights: 3, ev: 8, geysers: 3, pump: 0, laundry: 0 },
    { time: "07:30", lights: 3, ev: 8, geysers: 3, pump: 0, laundry: 0 },
  ],
  coordinated: [
    { time: "06:00", lights: 3, ev: 16, geysers: 6, pump: 0, laundry: 0 }, // 25 kW SAFE
    { time: "06:30", lights: 3, ev: 16, geysers: 0, pump: 4, laundry: 2 }, // 25 kW SAFE
    { time: "07:00", lights: 3, ev: 8, geysers: 6, pump: 4, laundry: 0 }, // 21 kW SAFE
    { time: "07:30", lights: 3, ev: 8, geysers: 3, pump: 0, laundry: 2 }, // 16 kW SAFE
  ],
};

function Scene5HostelMixed({ replayKey }: { replayKey: number }) {
  const [mode, setMode] = useState<Scene5Mode>("coordinated");
  const animateZero = useReplayPulse(replayKey, true);

  const isCoordinated = mode === "coordinated";
  const slots = HOSTEL_SLOTS[mode];
  const maxKwScale = 34;
  const capBottomPct = (25 / maxKwScale) * 100;

  // Thermometer targets:
  // Coordinated stays strictly inside [45°C, 60°C] (45.00 - 45.13°C)
  // Independent shows uncoordinated drift / drop below 45°C (42.8°C) and overshoot risk
  const geyser1Temp = isCoordinated ? 45.13 : 42.4;
  const geyser2Temp = isCoordinated ? 45.04 : 61.8;

  const tempToPct = (temp: number) => Math.max(5, Math.min(95, ((temp - 40) / 25) * 100));
  const bandBottomPct = ((45 - 40) / 25) * 100; // 20%
  const bandHeightPct = ((60 - 45) / 25) * 100; // 60%

  return (
    <div>
      <div className={styles.controlsRow}>
        <div className={styles.segmented} role="group" aria-label="Hostel feeder coordination mode">
          <button
            type="button"
            className={styles.segmentedBtn}
            aria-pressed={mode === "independent"}
            onClick={() => setMode("independent")}
          >
            Independent (31 kW Overload)
          </button>
          <button
            type="button"
            className={styles.segmentedBtn}
            aria-pressed={mode === "coordinated"}
            onClick={() => setMode("coordinated")}
          >
            Heliotrope Coordinated (25 kW Safe)
          </button>
        </div>

        <span className={`${styles.statusBadge} ${isCoordinated ? styles.badgeEmerald : styles.badgeCrimson}`}>
          {isCoordinated ? "25.0 kW SAFE · 0 min OVERLOAD" : "31.0 kW OVERLOAD · 60 min OVER LIMIT"}
        </span>
      </div>

      <div className={styles.kpiStrip}>
        <div className={`${styles.kpiCard} ${isCoordinated ? styles.kpiCardEmerald : styles.kpiCardCrimson}`}>
          <span className={styles.kpiLabel}>Hostel Feeder Peak (25 kW Cap)</span>
          <strong className={`${styles.kpiValue} ${isCoordinated ? styles.textEmerald : styles.textCrimson}`}>
            {isCoordinated ? "25.0 kW" : "31.0 kW"}
          </strong>
          <span className={styles.kpiSub}>{isCoordinated ? "0 min over limit" : "60 min over limit (+6.0 kW)"}</span>
        </div>

        <div className={`${styles.kpiCard} ${isCoordinated ? styles.kpiCardEmerald : styles.kpiCardAmber}`}>
          <span className={styles.kpiLabel}>Thermal Comfort Band</span>
          <strong className={`${styles.kpiValue} ${isCoordinated ? styles.textEmerald : styles.textAmber}`}>
            {isCoordinated ? "45.00 - 45.13°C" : "Band Violated"}
          </strong>
          <span className={styles.kpiSub}>Target band: [45°C, 60°C]</span>
        </div>

        <div className={`${styles.kpiCard} ${styles.kpiCardCyan}`}>
          <span className={styles.kpiLabel}>Mixed Load Classes</span>
          <strong className={styles.kpiValue}>4 Classes</strong>
          <span className={styles.kpiSub}>EV + Thermal + Atomic + Fixed</span>
        </div>

        <div className={styles.kpiCard}>
          <span className={styles.kpiLabel}>Atomic Loads Protected</span>
          <strong className={styles.kpiValue}>Pump + Laundry</strong>
          <span className={styles.kpiSub}>4 kW Pump · 2 kW Laundry</span>
        </div>
      </div>

      <div className={styles.hostelLayout}>
        {/* Left: Stacked feeder load bars */}
        <section className={styles.panel}>
          <div className={styles.panelHead}>
            <h2 className={styles.panelTitle}>Campus Hostel Mixed Feeder Stack (25 kW Limit)</h2>
            <div className={styles.bandLegend}>
              <span className={styles.bandLegendItem}>
                <i className={styles.swatch} style={{ background: "#52525b" }} /> Lights 3 kW
              </span>
              <span className={styles.bandLegendItem}>
                <i className={styles.swatch} style={{ background: "#38bdf8" }} /> 2x EV 16 kW
              </span>
              <span className={styles.bandLegendItem}>
                <i className={styles.swatch} style={{ background: "#f59e0b" }} /> 2x Geyser 6 kW
              </span>
              <span className={styles.bandLegendItem}>
                <i className={styles.swatch} style={{ background: "#a855f7" }} /> Pump 4 kW
              </span>
              <span className={styles.bandLegendItem}>
                <i className={styles.swatch} style={{ background: "#22c55e" }} /> Laundry 2 kW
              </span>
            </div>
          </div>

          <div className={styles.stackedChart}>
            {[0, 10, 20, 25, 31].map((tick) => (
              <span
                key={tick}
                className={styles.yAxisLabel}
                style={{ bottom: `${(tick / maxKwScale) * 100}%` }}
              >
                {tick} kW
              </span>
            ))}

            <div className={styles.capLineHostel} style={{ bottom: `${capBottomPct}%` }}>
              <span className={styles.capLineHostelTag}>25 kW FEEDER CAP</span>
            </div>

            {slots.map((slot) => {
              const total = slot.lights + slot.ev + slot.geysers + slot.pump + slot.laundry;
              const over = total > 25;
              const segHeight = (kw: number) =>
                animateZero || kw === 0 ? "0%" : `${(kw / maxKwScale) * 100}%`;

              return (
                <div key={slot.time} className={styles.stackCol}>
                  <div className={`${styles.stackTotalTag} ${over ? styles.textCrimson : styles.textEmerald}`}>
                    {total.toFixed(1)} kW
                  </div>
                  <div className={styles.stackBarWrap} style={{ height: "100%" }}>
                    <div
                      className={styles.stackSeg}
                      style={{ height: segHeight(slot.lights), backgroundColor: "#52525b" }}
                    >
                      {slot.lights}
                    </div>
                    <div
                      className={styles.stackSeg}
                      style={{
                        height: segHeight(slot.ev),
                        backgroundColor: over ? "#ef4444" : "#38bdf8",
                        color: over ? "#ffffff" : "#031520",
                      }}
                    >
                      {slot.ev > 0 ? `EV ${slot.ev}` : ""}
                    </div>
                    <div
                      className={styles.stackSeg}
                      style={{
                        height: segHeight(slot.geysers),
                        backgroundColor: "#f59e0b",
                        color: "#1b1002",
                      }}
                    >
                      {slot.geysers > 0 ? `G ${slot.geysers}` : ""}
                    </div>
                    <div
                      className={styles.stackSeg}
                      style={{ height: segHeight(slot.pump), backgroundColor: "#a855f7" }}
                    >
                      {slot.pump > 0 ? `P ${slot.pump}` : ""}
                    </div>
                    <div
                      className={styles.stackSeg}
                      style={{
                        height: segHeight(slot.laundry),
                        backgroundColor: "#22c55e",
                        color: "#02130a",
                      }}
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
              <span key={s.time}>{s.time} IST</span>
            ))}
          </div>
        </section>

        {/* Right: Dual vertical thermometer gauges */}
        <section className={styles.panel}>
          <div className={styles.panelHead}>
            <h2 className={styles.panelTitle}>Hostel Thermal Gauges</h2>
            <span className={`${styles.statusBadge} ${isCoordinated ? styles.badgeEmerald : styles.badgeCrimson}`}>
              [45°C, 60°C] Band
            </span>
          </div>

          <div className={styles.thermoGrid}>
            {[
              { name: "Geyser Tank 1", temp: geyser1Temp },
              { name: "Geyser Tank 2", temp: geyser2Temp },
            ].map((g) => {
              const inBand = g.temp >= 45 && g.temp <= 60;
              return (
                <div key={g.name} className={styles.thermoCard}>
                  <span className={styles.bayName}>{g.name}</span>
                  <div className={styles.thermoTube}>
                    <div
                      className={styles.thermoSafeBand}
                      style={{ bottom: `${bandBottomPct}%`, height: `${bandHeightPct}%` }}
                    />
                    <div
                      className={styles.thermoMercury}
                      style={{
                        height: `${animateZero ? 10 : tempToPct(g.temp)}%`,
                        backgroundColor: inBand ? "#22c55e" : "#ef4444",
                      }}
                    />
                  </div>
                  <div className={`${styles.thermoTemp} ${inBand ? styles.textEmerald : styles.textCrimson}`}>
                    {g.temp.toFixed(2)}°C
                  </div>
                  <span className={`${styles.bayState} ${inBand ? styles.textEmerald : styles.textCrimson}`}>
                    {inBand ? "IN BAND [45, 60]" : "OUT OF BAND"}
                  </span>
                </div>
              );
            })}
          </div>

          <div className={styles.footnote}>
            <span>Coordinated tanks hold 45.00-45.13°C while un-stacking EV + Pump + Laundry</span>
          </div>
        </section>
      </div>
    </div>
  );
}

const SCENE_TITLES: Record<SceneId, { eyebrow: string; title: string; lead: string }> = {
  1: {
    eyebrow: "Scene 1 of 5 · Shared Feeder Benchmark",
    title: "Four Dispatch Modes on a 20 kW Transformer",
    lead: "Independent charging trips the breaker at 50 kW; ASAP strands 2 bays; Pure Carbon strands all 6 at Hour 2; Heliotrope delivers 4.0 kWh to all 6 bays at 18 kW safe.",
  },
  2: {
    eyebrow: "Scene 2 of 5 · Discrete Packing Cliff",
    title: "Why 6 kWh Fails Even When 36 <= 36",
    lead: "Continuous fluid math assumes 18 kW x 2 h = 36 kWh, but two 8 kW chargers plus 2 kW lights leave a 2 kW stranded gap in every 20 kW slot, capping usable capacity at 32 kWh.",
  },
  3: {
    eyebrow: "Scene 3 of 5 · MPERC Time-of-Day Arbitrage",
    title: "Balanced Mode Shift: -₹22.40 for +32 g CO2",
    lead: "Shifting one 8 kWh flex block from Morning Peak (08:30 IST, ₹8.40/kWh) to Solar (10:00 IST, ₹5.60/kWh) cuts cost by 6.5% with less than 1% carbon delta.",
  },
  4: {
    eyebrow: "Scene 4 of 5 · Rolling Horizon Recovery",
    title: "Commitment-Frozen Missed-Start Recovery (Plan v1 -> v2)",
    lead: "When Bay 1 misses Slot 0, already-committed bays lock in place with zero churn while Bay 1 slides cleanly into Slot 1 headroom at 18 kW safe.",
  },
  5: {
    eyebrow: "Scene 5 of 5 · Campus Microgrid Unification",
    title: "Unified Campus Hostel Mixed Feeder (25 kW Cap)",
    lead: "Coordinating EV chargers, hostel thermal geysers, water pump, and laundry un-stacks a 31 kW overload down to 25 kW safe while holding tanks inside [45°C, 60°C].",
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

  const meta = SCENE_TITLES[scene];

  return (
    <div className={styles.shell}>
      <div className={styles.gridBg} />

      <div className={styles.workspace}>
        <header className={styles.topBar}>
          <div className={styles.brandGroup}>
            <span className={styles.brand}>Heliotrope</span>
            <span className={styles.routeTag}>IIT Indore · Stage Deck</span>
          </div>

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
                <span className={styles.sceneShortLabel}>{item.short}</span>
              </button>
            ))}
          </nav>

          <div className={styles.topRight}>
            <Link href="/dashboard/coordinator?source=india" className={styles.coordLink}>
              <span>Open Live Coordinator</span>
              <ArrowRightIcon />
            </Link>
          </div>
        </header>

        <section className={styles.sceneHeader}>
          <div className={styles.sceneTitleBlock}>
            <div className={styles.eyebrowRow}>
              <span className={styles.eyebrow}>{meta.eyebrow}</span>
              <span className={styles.keyHint}>ArrowLeft / ArrowRight switch · Space replay</span>
            </div>
            <h1>{meta.title}</h1>
            <p className={styles.sceneLead}>{meta.lead}</p>
          </div>

          <div className={styles.headerActions}>
            <button type="button" className={styles.secondaryBtn} onClick={triggerReplay}>
              Replay Scene (Space)
            </button>
          </div>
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
