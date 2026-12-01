"""Bounded feeder scenarios using live NESO grid data and receding-horizon recovery."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import threading
import time
from typing import Literal
from urllib.error import URLError
from urllib.request import Request, urlopen

from ..domain.carbon import CarbonPoint, CarbonSignal, Quality, SignalType
from ..domain.coordination import (
    CoordinationMode, CoordinationRequest, CoordinationWeights, FairnessMode, Participant, SharedResource,
)
from ..domain.execution import JobStatus
from ..domain.horizon import SchedulingHorizon
from ..domain.loads import LoadSpec, LoadType
from ..domain.scheduling import ScheduleStatus, SchedulerConfig, SchedulerInput, SchedulerResult
from .carbon_provider import ProviderNotAvailable
from .coordinator import MultiUserCoordinator
from .feeder_readiness import (
    CHECKPOINT_MINUTES,
    assert_per_bay_power_limit,
    charging_cost_inr,
    compare_early_departure,
)
from .providers.csv_provider import CSVConfig, CSVProvider, ProviderDataInvalid
from .receding import RecedingHorizon, RemainingInfeasible, freeze_commitment
from .schedulers.asap import ASAPScheduler


ReplayCase = Literal["shared-feeder", "short-deadline"]
GridSource = Literal["live", "audited"]
CAPACITY_KW = 20
BASELINE_KW = 2
SLOT = timedelta(minutes=30)
SLOT_COUNT = 12
NESO_API_BASE = "https://api.carbonintensity.org.uk/intensity"
LIVE_SOURCE = "NESO Carbon Intensity API, Great Britain (Live)"
CACHED_SOURCE = "NESO Carbon Intensity API (Cached real snapshot)"
AUDITED_SOURCE = "NESO Carbon Intensity API, Great Britain (Dec 1, 2026 actuals)"
AUDITED_DATE = "2026-12-01"
AUDITED_START = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
AUDITED_URL = f"{NESO_API_BASE}/date/{AUDITED_DATE}"
LIVE_CSV = Path(__file__).resolve().parents[2] / "data" / "feeder-grid-live.csv"
AUDITED_CSV = Path(__file__).resolve().parents[2] / "data" / "feeder-grid.csv"
LIVE_CACHE_TTL_SECONDS = 600
FEASIBLE = (ScheduleStatus.OPTIMAL, ScheduleStatus.FEASIBLE)
COORDINATOR = MultiUserCoordinator()

IST = timezone(timedelta(hours=5, minutes=30))
MPERC_TARIFF_LABEL = "MPERC FY 2026-27 HT ToD reference"
MPERC_BASE_RATE_INR_PER_KWH = 7.0
MPERC_SOLAR_RATE_INR_PER_KWH = round(MPERC_BASE_RATE_INR_PER_KWH * 0.8, 2)
MPERC_PEAK_RATE_INR_PER_KWH = round(MPERC_BASE_RATE_INR_PER_KWH * 1.2, 2)

_live_cache_lock = threading.Lock()
_live_cache: tuple[datetime, float, CarbonSignal, dict] | None = None


def live_meta_path(csv_path: Path) -> Path:
    return csv_path.with_suffix(".meta.json")


def _current_slot_start(now: datetime | None = None) -> datetime:
    utc_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    minute = 0 if utc_now.minute < 30 else 30
    return utc_now.replace(minute=minute, second=0, microsecond=0)


def live_neso_url(start: datetime) -> str:
    return f"{NESO_API_BASE}/{start.strftime('%Y-%m-%dT%H:%MZ')}/fw24h"


def _fetch_neso_rows(url: str) -> list[dict]:
    request = Request(url, headers={"Accept": "application/json"})
    with urlopen(request, timeout=10) as response:
        payload = json.load(response)
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("NESO response missing data list")
    return rows


def _parse_neso_rows(rows: list[dict], start: datetime) -> list[CarbonPoint]:
    by_slot: dict[datetime, tuple[int, bool]] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("from"), str):
            continue
        raw_from = row["from"].strip()
        if raw_from.endswith("Z"):
            raw_from = raw_from[:-1] + "+00:00"
        slot_ts = datetime.fromisoformat(raw_from).astimezone(timezone.utc)
        intensity = row.get("intensity")
        if not isinstance(intensity, dict):
            continue
        actual = intensity.get("actual")
        forecast = intensity.get("forecast")
        if isinstance(actual, (int, float)) and not isinstance(actual, bool) and actual >= 0:
            by_slot[slot_ts] = (int(round(actual)), False)
        elif isinstance(forecast, (int, float)) and not isinstance(forecast, bool) and forecast >= 0:
            by_slot[slot_ts] = (int(round(forecast)), True)

    points: list[CarbonPoint] = []
    for i in range(SLOT_COUNT):
        slot_ts = start + i * SLOT
        entry = by_slot.get(slot_ts)
        if entry is None:
            raise ValueError(f"NESO response missing slot {slot_ts.isoformat()}")
        value, is_forecast = entry
        points.append(
            CarbonPoint(
                time=slot_ts,
                gco2_per_kwh=value,
                signal_type=SignalType.AVERAGE,
                quality=Quality.ESTIMATED if is_forecast else Quality.MEASURED,
                is_forecast=is_forecast,
                source=LIVE_SOURCE,
            )
        )
    return points


def _persist_live_snapshot(csv_path: Path, points: list[CarbonPoint], meta: dict) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    pending = csv_path.with_suffix(".tmp")
    lines = ["timestamp,carbon_intensity_gco2_per_kwh\n"]
    lines.extend(f"{p.time.isoformat()},{int(round(p.gco2_per_kwh))}\n" for p in points)
    pending.write_text("".join(lines), encoding="utf-8")
    pending.replace(csv_path)

    sha256 = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    meta_path = live_meta_path(csv_path)
    meta_pending = meta_path.with_suffix(".tmp")
    meta_pending.write_text(json.dumps({**meta, "sha256": sha256}, indent=2) + "\n", encoding="utf-8")
    meta_pending.replace(meta_path)


def _load_verified_disk_snapshot(
    csv_path: Path,
    *,
    prov_type: Literal["CACHED", "AUDITED"],
    source_label: str,
    default_start: datetime | None = None,
    default_fetched_at: str | None = None,
    default_url: str | None = None,
) -> tuple[CarbonSignal, dict] | None:
    meta_path = live_meta_path(csv_path)
    if not csv_path.is_file() or not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        actual_sha = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(meta, dict) or meta.get("sha256") != actual_sha:
        return None

    raw_start = meta.get("start")
    if isinstance(raw_start, str) and raw_start.strip():
        try:
            snap_start = datetime.fromisoformat(raw_start.replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            return None
    elif default_start is not None:
        snap_start = default_start
    else:
        return None

    raw_fetched = meta.get("fetched_at") or meta.get("date") or default_fetched_at
    if not isinstance(raw_fetched, str) or not raw_fetched.strip():
        return None

    end = snap_start + SLOT_COUNT * SLOT
    try:
        points, _, _ = CSVProvider(CSVConfig(path=str(csv_path))).get_signal(snap_start, end, 30)
    except (ValueError, ProviderDataInvalid):
        return None
    for p in points:
        p.source = source_label
        if prov_type == "AUDITED":
            p.is_forecast = False
            p.quality = Quality.MEASURED
    url = meta.get("url")
    resolved_url = url.strip() if isinstance(url, str) and url.strip() else default_url
    provenance = {
        "type": prov_type,
        "label": source_label,
        "url": resolved_url,
        "fetched_at": raw_fetched.strip(),
        "window_start": snap_start.isoformat(),
        "window_end": end.isoformat(),
    }
    return CarbonSignal(start=snap_start, end=end, resolution_minutes=30, points=points, source=source_label), provenance


def _load_verified_cached_snapshot(csv_path: Path) -> tuple[CarbonSignal, dict] | None:
    return _load_verified_disk_snapshot(
        csv_path,
        prov_type="CACHED",
        source_label=CACHED_SOURCE,
    )


def _load_verified_audited_snapshot(csv_path: Path) -> tuple[CarbonSignal, dict] | None:
    return _load_verified_disk_snapshot(
        csv_path,
        prov_type="AUDITED",
        source_label=AUDITED_SOURCE,
        default_start=AUDITED_START,
        default_fetched_at=AUDITED_DATE,
        default_url=AUDITED_URL,
    )


def fetch_audited_snapshot(csv_path: Path = AUDITED_CSV) -> tuple[CarbonSignal, dict]:
    """Fetch the historical Dec 1, 2026 NESO actuals and persist with a SHA-256 sidecar."""
    rows = _fetch_neso_rows(AUDITED_URL)
    points = _parse_neso_rows(rows, AUDITED_START)
    for p in points:
        p.source = AUDITED_SOURCE
        p.is_forecast = False
        p.quality = Quality.MEASURED
    fetched_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    _persist_live_snapshot(
        csv_path,
        points,
        {
            "source": "NESO Carbon Intensity API, Great Britain",
            "url": AUDITED_URL,
            "date": AUDITED_DATE,
            "start": AUDITED_START.isoformat(),
            "fetched_at": fetched_at,
        },
    )
    loaded = _load_verified_audited_snapshot(csv_path)
    if loaded is None:
        raise ProviderNotAvailable("Audited NESO snapshot could not be verified after writing.")
    return loaded


def clear_replay_cache() -> None:
    global _live_cache
    with _live_cache_lock:
        _live_cache = None
    _solve_replay.cache_clear()


def mperc_tod_rate_and_band(timestamp: datetime) -> tuple[float, Literal["solar", "peak", "night"]]:
    """MPERC FY 2026-27 HT Time-of-Day reference tariff evaluated in IST."""
    hour = timestamp.astimezone(IST).hour
    if 9 <= hour < 17:
        return MPERC_SOLAR_RATE_INR_PER_KWH, "solar"
    if (6 <= hour < 9) or (17 <= hour < 22):
        return MPERC_PEAK_RATE_INR_PER_KWH, "peak"
    return MPERC_BASE_RATE_INR_PER_KWH, "night"


def tariff_metadata() -> dict:
    return {
        "label": MPERC_TARIFF_LABEL,
        "currency": "INR",
        "symbol": "₹",
        "timezone": "Asia/Kolkata",
        "base_rate_inr_per_kwh": MPERC_BASE_RATE_INR_PER_KWH,
        "bands": {
            "solar": {
                "label": "Solar (09:00–17:00 IST)",
                "rate_inr_per_kwh": MPERC_SOLAR_RATE_INR_PER_KWH,
                "adjustment": "-20% rebate",
            },
            "peak": {
                "label": "Peak (06:00–09:00, 17:00–22:00 IST)",
                "rate_inr_per_kwh": MPERC_PEAK_RATE_INR_PER_KWH,
                "adjustment": "+20% surcharge",
            },
            "night": {
                "label": "Night (22:00–06:00 IST)",
                "rate_inr_per_kwh": MPERC_BASE_RATE_INR_PER_KWH,
                "adjustment": "Base rate",
            },
        },
    }


def replay_signal(source: GridSource = "live") -> tuple[CarbonSignal, dict]:
    if source == "audited":
        audited = _load_verified_audited_snapshot(AUDITED_CSV)
        if audited is None:
            raise ProviderNotAvailable(
                "Audited Dec 1 NESO snapshot is missing or failed SHA-256 verification. Run fetch_feeder_grid.py --source audited."
            )
        return audited

    global _live_cache
    start = _current_slot_start()
    end = start + SLOT_COUNT * SLOT
    now_mono = time.monotonic()
    with _live_cache_lock:
        if _live_cache is not None:
            cached_start, cached_at_mono, cached_signal, cached_prov = _live_cache
            if cached_start == start and (now_mono - cached_at_mono) < LIVE_CACHE_TTL_SECONDS:
                return cached_signal, cached_prov

    url = live_neso_url(start)
    try:
        rows = _fetch_neso_rows(url)
        points = _parse_neso_rows(rows, start)
        fetched_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        signal = CarbonSignal(start=start, end=end, resolution_minutes=30, points=points, source=LIVE_SOURCE)
        provenance = {
            "type": "LIVE",
            "label": LIVE_SOURCE,
            "url": url,
            "fetched_at": fetched_at,
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
        }
        try:
            _persist_live_snapshot(
                LIVE_CSV,
                points,
                {
                    "source": LIVE_SOURCE,
                    "url": url,
                    "start": start.isoformat(),
                    "fetched_at": fetched_at,
                },
            )
        except OSError:
            pass
        with _live_cache_lock:
            _live_cache = (start, time.monotonic(), signal, provenance)
        return signal, provenance
    except (OSError, URLError, TimeoutError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        cached = _load_verified_cached_snapshot(LIVE_CSV)
        if cached is not None:
            return cached
        raise ProviderNotAvailable(
            f"Live NESO carbon intensity could not be fetched and no verified real snapshot is available ({exc})."
        ) from exc


def replay_request(
    signal: CarbonSignal,
    scenario: ReplayCase,
    fairness: FairnessMode,
    *,
    guarantee: bool = False,
) -> CoordinationRequest:
    deadline = signal.start + timedelta(hours=2 if scenario == "short-deadline" else 6)
    checkpoint = signal.start + timedelta(minutes=CHECKPOINT_MINUTES)
    participants = [Participant(id=f"bay-{i}", name=f"Bay {i}") for i in range(1, 7)]
    if guarantee and scenario == "shared-feeder":
        jobs: list[LoadSpec] = []
        for p in participants:
            # Disjoint release/deadline at Hour 2 prevents a bay from running
            # Stage 1 (floor) and Stage 2 (flex) in the same 30-min slot.
            jobs.append(LoadSpec(
                id=f"{p.id}-floor", participant_id=p.id, normalized_name=f"{p.name} (Hr 2 floor)",
                category="EV charging", job_type=LoadType.DEFERRABLE_ATOMIC, power_kw=8,
                duration_minutes=30, release_at=signal.start, deadline_at=checkpoint,
            ))
            jobs.append(LoadSpec(
                id=f"{p.id}-flex", participant_id=p.id, normalized_name=f"{p.name} (Flex)",
                category="EV charging", job_type=LoadType.DEFERRABLE_ATOMIC, power_kw=8,
                duration_minutes=30, release_at=checkpoint, deadline_at=deadline,
            ))
    else:
        jobs = [LoadSpec(
            id=p.id, participant_id=p.id, normalized_name=p.name, category="EV charging",
            job_type=LoadType.DEFERRABLE_ATOMIC, power_kw=8, duration_minutes=60,
            release_at=signal.start, deadline_at=deadline,
        ) for p in participants]
    return CoordinationRequest(
        participants=participants,
        shared_resource=SharedResource(capacity_kw=CAPACITY_KW, timestep_minutes=30),
        jobs=jobs,
        baseline_kw=[BASELINE_KW] * len(signal.points),
        carbon_resolution_minutes=30,
        fairness_mode=fairness,
        weights=CoordinationWeights(congestion=0, inconvenience=0.5),
        solver_config=SchedulerConfig(time_limit_seconds=2),
    )


def _allocations(result: SchedulerResult) -> dict[str, dict[int, int]]:
    return {job.job_id: {a.slot: a.power_w for a in job.allocations} for job in result.schedule}


def _assert_atomic_contiguity(merged: SchedulerInput, allocs: dict[str, dict[int, int]]) -> None:
    for job in merged.jobs:
        if job.job_type is not LoadType.DEFERRABLE_ATOMIC:
            continue
        active = sorted(slot for slot, power_w in allocs.get(job.id, {}).items() if power_w > 0)
        if len(active) != (job.duration_slots or 0):
            raise RuntimeError(f"Replay changed atomic duration for {job.id}")
        if active and active != list(range(active[0], active[0] + len(active))):
            raise RuntimeError(f"Replay broke atomic contiguity for {job.id}: {active}")


def _recover(request: CoordinationRequest, merged: SchedulerInput, solved: SchedulerResult) -> dict:
    before = _allocations(solved)
    started = min(min(slots) for slots in before.values())
    missed = min(job_id for job_id, slots in before.items() if min(slots) == started)
    current = started + 1
    delivered = {job: {s: p for s, p in slots.items() if s < current}
                 for job, slots in before.items() if job != missed}
    states: dict[str, JobStatus] = {}
    for job in merged.jobs:
        if job.id == missed:
            states[job.id] = JobStatus.MISSED
            continue
        slots = delivered.get(job.id)
        if not slots:
            continue
        if job.job_type is LoadType.DEFERRABLE_ATOMIC and len([s for s, p in slots.items() if p > 0]) >= (job.duration_slots or 0):
            states[job.id] = JobStatus.COMPLETED
        else:
            states[job.id] = JobStatus.RUNNING
    receding = RecedingHorizon(
        solve_fn=lambda remaining: COORDINATOR._solve_coordinated(request, remaining),
        commitment_slots=1,
    )
    event = {"job_id": missed, "timestamp": merged.horizon.slot_start(current),
             "missed_start": merged.horizon.slot_start(started)}
    try:
        remaining, _ = receding.remaining_input(merged, states, delivered, {}, current)
    except RemainingInfeasible as exc:
        return {**event, "status": "INFEASIBLE", "reason": exc.reason}
    excluded = frozenset({missed})
    _, _, frozen = freeze_commitment(remaining, before, current, receding.commitment_slots, excluded)
    repaired, changes, _, lifted = receding.replan(
        merged, before, remaining, current, "MISSED_START", never_freeze=excluded,
    )
    if repaired.status not in FEASIBLE:
        return {**event, "status": repaired.status.value, "reason": repaired.reason or "No revised plan was applied."}
    if lifted:
        return {**event, "status": "REJECTED", "reason": "Recovery requires moving a committed charge."}
    if not changes:
        return {**event, "status": repaired.status.value, "reason": "No revised plan was applied."}

    repaired_allocs = _allocations(repaired)
    after = {
        job.id: {**delivered.get(job.id, {}), **{s: p for s, p in repaired_allocs.get(job.id, {}).items() if s >= current}}
        for job in merged.jobs
    }
    if any(after[job] != before[job] for job in frozen):
        raise RuntimeError("Replay changed a committed allocation")
    _assert_atomic_contiguity(merged, after)
    assert_per_bay_power_limit(merged, after)
    profile = [merged.baseline.at(s) + sum(slots.get(s, 0) for slots in after.values())
               for s in range(merged.horizon.slot_count)]
    if any(watts > merged.capacity_at(s) for s, watts in enumerate(profile)):
        raise RuntimeError("Replay exceeded feeder capacity")
    if any(sum(after[job.id].values()) != sum(before[job.id].values()) or
           max(after[job.id]) >= job.deadline_slot for job in merged.jobs):
        raise RuntimeError("Replay changed required charge or missed a deadline")
    return {
        **event, "status": repaired.status.value, "version": 2,
        "committed_jobs": frozen, "profile_kw": [watts / 1000 for watts in profile],
        "changes": [change.model_dump(mode="json") for change in changes],
    }


@lru_cache(maxsize=16)
def _solve_replay(
    scenario: ReplayCase,
    fairness: FairnessMode,
    guarantee: bool,
    points_key: tuple[tuple[str, int, bool], ...],
    provenance_items: tuple[tuple[str, str | None], ...],
) -> tuple[dict, CoordinationRequest, SchedulerInput, SchedulerResult | None]:
    provenance = dict(provenance_items)
    source = provenance["label"] or LIVE_SOURCE
    points = [
        CarbonPoint(
            time=datetime.fromisoformat(ts),
            gco2_per_kwh=val,
            signal_type=SignalType.AVERAGE,
            quality=Quality.ESTIMATED if is_fc else Quality.MEASURED,
            is_forecast=is_fc,
            source=source,
        )
        for ts, val, is_fc in points_key
    ]
    start = points[0].time
    end = start + SLOT_COUNT * SLOT
    signal = CarbonSignal(start=start, end=end, resolution_minutes=30, points=points, source=source)
    request = replay_request(signal, scenario, fairness, guarantee=False)
    horizon = SchedulingHorizon.create(signal.start, signal.end, signal.resolution_minutes)
    independent_request = request.model_copy(update={"coordination_mode": CoordinationMode.INDEPENDENT})
    independent = COORDINATOR.coordinate(independent_request, signal, horizon=horizon)
    coordinated, solved, merged = COORDINATOR.coordinate_detailed(request, signal, horizon=horizon)
    if solved is not None:
        assert_per_bay_power_limit(merged, _allocations(solved))
    asap = ASAPScheduler().schedule(merged)
    if asap.status in FEASIBLE:
        assert_per_bay_power_limit(merged, _allocations(asap))

    rates_and_bands = [mperc_tod_rate_and_band(p.time) for p in signal.points]
    rates_inr = [rate for rate, _ in rates_and_bands]

    asap_profile_kw = [watts / 1000 for watts in asap.slot_load_w] if asap.status in FEASIBLE else []
    asap_co2 = sum(
        (watts - merged.baseline.at(i)) * horizon.slot_hours * signal.points[i].gco2_per_kwh / 1_000_000
        for i, watts in enumerate(asap.slot_load_w)
    ) if asap.status in FEASIBLE else None
    asap_cost_inr = (
        charging_cost_inr(asap_profile_kw, BASELINE_KW, rates_inr, 30)
        if asap_profile_kw
        else None
    )

    guaranteed_res = None
    solved_guaranteed = None
    merged_guaranteed = None
    if scenario == "shared-feeder":
        guaranteed_request = replay_request(signal, scenario, fairness, guarantee=True)
        guaranteed_res, solved_guaranteed, merged_guaranteed = COORDINATOR.coordinate_detailed(
            guaranteed_request, signal, horizon=horizon
        )
        if solved_guaranteed is not None:
            assert_per_bay_power_limit(merged_guaranteed, _allocations(solved_guaranteed))

    ind_profile_kw = [point.total_kw for point in independent.aggregate_profile]
    coord_profile_kw = [point.total_kw for point in coordinated.aggregate_profile]
    guar_profile_kw = [point.total_kw for point in guaranteed_res.aggregate_profile] if guaranteed_res else []

    comparison = {
        "independent": independent.model_dump(mode="json"),
        "coordinated": coordinated.model_dump(mode="json"),
        "guaranteed": guaranteed_res.model_dump(mode="json") if guaranteed_res is not None else None,
        "asap": {
            "status": asap.status.value,
            "profile_kw": asap_profile_kw,
            "co2_kg": asap_co2,
            "cost_inr": asap_cost_inr,
        },
        "costs_inr": {
            "independent": charging_cost_inr(ind_profile_kw, BASELINE_KW, rates_inr, 30) if ind_profile_kw else None,
            "asap": asap_cost_inr,
            "coordinated": charging_cost_inr(coord_profile_kw, BASELINE_KW, rates_inr, 30) if coord_profile_kw else None,
            "guaranteed": charging_cost_inr(guar_profile_kw, BASELINE_KW, rates_inr, 30) if guar_profile_kw else None,
        },
        "solver": (
            (solved_guaranteed if guarantee and solved_guaranteed is not None else solved).solver.model_dump(mode="json")
            if (solved_guaranteed if guarantee and solved_guaranteed is not None else solved)
            else None
        ),
    }
    diagnostic = None
    if scenario == "short-deadline" and coordinated.status == "INFEASIBLE":
        relaxed = request.model_copy(update={"jobs": [
            job.model_copy(update={"deadline_at": job.deadline_at + timedelta(hours=1)}) for job in request.jobs
        ]})
        retest = COORDINATOR.coordinate(relaxed, signal, horizon=horizon)
        diagnostic = {"available_kwh": (CAPACITY_KW - BASELINE_KW) * 2,
                      "extension_minutes": 60, "retest_status": retest.status}
    early_departure = (
        compare_early_departure(
            merged,
            asap,
            solved,
            merged_guaranteed=merged_guaranteed,
            guaranteed=solved_guaranteed,
            rates_inr_per_kwh=rates_inr,
        )
        if scenario == "shared-feeder"
        else None
    )
    payload = {
        "capacity_kw": CAPACITY_KW, "baseline_kw": BASELINE_KW, "slot_minutes": 30,
        "required_kwh": sum(job.power_kw * job.duration_minutes / 60 for job in request.jobs),
        "deadline": request.jobs[0].deadline_at,
        "active_plan": "guaranteed" if guarantee and guaranteed_res is not None else "coordinated",
        "carbon": provenance,
        "tariff": tariff_metadata(),
        "slots": [
            {
                "timestamp": p.time,
                "gco2_per_kwh": p.gco2_per_kwh,
                "tariff_inr_per_kwh": rate,
                "tariff_band": band,
            }
            for p, (rate, band) in zip(signal.points, rates_and_bands, strict=True)
        ],
        "comparison": comparison,
        "diagnostic": diagnostic,
        "early_departure": early_departure,
    }
    if guarantee and guaranteed_res is not None and merged_guaranteed is not None and solved_guaranteed is not None:
        return payload, guaranteed_request, merged_guaranteed, solved_guaranteed
    return payload, request, merged, solved


def run_replay(
    scenario: ReplayCase,
    fairness: FairnessMode,
    disruption: bool = False,
    guarantee: bool = False,
    source: GridSource = "live",
) -> dict:
    signal, provenance = replay_signal(source=source)
    points_key = tuple(
        (p.time.isoformat(), int(round(p.gco2_per_kwh)), bool(p.is_forecast))
        for p in signal.points
    )
    provenance_items = tuple(sorted(provenance.items()))
    payload, request, merged, solved = _solve_replay(
        scenario, fairness, guarantee, points_key, provenance_items
    )
    recovery = _recover(request, merged, solved) if disruption and solved is not None else None
    return {**payload, "recovery": recovery}
