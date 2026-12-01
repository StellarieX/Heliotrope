"""Bounded feeder scenarios and a stateless replay of a missed charger start."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from typing import Literal

from ..domain.carbon import CarbonPoint, CarbonSignal
from ..domain.coordination import (
    CoordinationMode, CoordinationRequest, CoordinationWeights, FairnessMode, Participant, SharedResource,
)
from ..domain.execution import JobStatus
from ..domain.horizon import SchedulingHorizon
from ..domain.loads import LoadSpec, LoadType
from ..domain.scheduling import ScheduleStatus, SchedulerConfig, SchedulerInput, SchedulerResult
from .coordinator import MultiUserCoordinator
from .feeder_readiness import (
    CHECKPOINT_MINUTES,
    assert_per_bay_power_limit,
    charging_cost_inr,
    compare_early_departure,
)
from .providers.csv_provider import CSVConfig, CSVProvider
from .receding import RecedingHorizon, RemainingInfeasible, freeze_commitment
from .schedulers.asap import ASAPScheduler


ReplayCase = Literal["shared-feeder", "short-deadline"]
CAPACITY_KW = 20
BASELINE_KW = 2
SLOT = timedelta(minutes=30)
SLOT_COUNT = 12
HISTORICAL_START = datetime(2026, 12, 1, tzinfo=timezone.utc)
HISTORICAL_SOURCE = "NESO Carbon Intensity API, Great Britain"
HISTORICAL_URL = "https://api.carbonintensity.org.uk/intensity/date/2026-12-01"
HISTORICAL_CSV = Path(__file__).resolve().parents[2] / "data" / "feeder-grid.csv"
LOCAL_CSV_SOURCE = "Local CSV snapshot"
SYNTHETIC_INTENSITY = (385, 360, 330, 280, 215, 150, 125, 135, 150, 195, 255, 310)
FEASIBLE = (ScheduleStatus.OPTIMAL, ScheduleStatus.FEASIBLE)
COORDINATOR = MultiUserCoordinator()

IST = timezone(timedelta(hours=5, minutes=30))
MPERC_TARIFF_LABEL = "MPERC FY 2026-27 HT ToD reference"
MPERC_BASE_RATE_INR_PER_KWH = 7.0
MPERC_SOLAR_RATE_INR_PER_KWH = round(MPERC_BASE_RATE_INR_PER_KWH * 0.8, 2)
MPERC_PEAK_RATE_INR_PER_KWH = round(MPERC_BASE_RATE_INR_PER_KWH * 1.2, 2)


def historical_meta_path(csv_path: Path) -> Path:
    return csv_path.with_suffix(".meta.json")


def _verified_csv_provenance(csv_path: Path) -> tuple[str, str | None]:
    meta_path = historical_meta_path(csv_path)
    if not meta_path.is_file():
        return LOCAL_CSV_SOURCE, None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        actual_sha = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    except OSError:
        return LOCAL_CSV_SOURCE, None
    except json.JSONDecodeError:
        return LOCAL_CSV_SOURCE, None
    if (
        isinstance(meta, dict)
        and meta.get("sha256") == actual_sha
        and isinstance(meta.get("source"), str)
        and meta["source"].strip()
    ):
        url = meta.get("url")
        return meta["source"].strip(), url if isinstance(url, str) and url.strip() else None
    return LOCAL_CSV_SOURCE, None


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


def replay_signal() -> tuple[CarbonSignal, dict]:
    start = HISTORICAL_START
    end = start + SLOT_COUNT * SLOT
    if HISTORICAL_CSV.is_file():
        points, _, _ = CSVProvider(CSVConfig(path=str(HISTORICAL_CSV))).get_signal(start, end, 30)
        source, url = _verified_csv_provenance(HISTORICAL_CSV)
        return CarbonSignal(start=start, end=end, resolution_minutes=30, points=points, source=source), {
            "type": "AVERAGE", "label": source, "url": url,
        }
    source = "Synthetic grid profile"
    points = [CarbonPoint(time=start + i * SLOT, gco2_per_kwh=value, source=source)
              for i, value in enumerate(SYNTHETIC_INTENSITY)]
    return CarbonSignal(start=start, end=end, resolution_minutes=30, points=points, source=source), {
        "type": "SYNTHETIC", "label": source, "url": None,
    }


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
def _run_replay(
    scenario: ReplayCase,
    fairness: FairnessMode,
    guarantee: bool,
    snapshot_version: tuple[int | None, int | None],
) -> tuple[dict, CoordinationRequest, SchedulerInput, SchedulerResult | None]:
    # The snapshot's modification times key the cache so installing a local
    # historical series or sidecar does not require restarting the backend.
    signal, provenance = replay_signal()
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
) -> dict:
    try:
        csv_mtime = HISTORICAL_CSV.stat().st_mtime_ns
    except FileNotFoundError:
        csv_mtime = None
    try:
        meta_mtime = historical_meta_path(HISTORICAL_CSV).stat().st_mtime_ns
    except FileNotFoundError:
        meta_mtime = None
    payload, request, merged, solved = _run_replay(
        scenario, fairness, guarantee, (csv_mtime, meta_mtime)
    )
    recovery = _recover(request, merged, solved) if disruption and solved is not None else None
    return {**payload, "recovery": recovery}
