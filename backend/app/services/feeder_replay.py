"""Bounded feeder scenarios and a stateless replay of a missed charger start."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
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
from .feeder_readiness import compare_early_departure
from .providers.csv_provider import CSVConfig, CSVProvider
from .receding import RecedingHorizon, RemainingInfeasible, freeze_commitment
from .schedulers.asap import ASAPScheduler


ReplayCase = Literal["shared-feeder", "short-deadline"]
CAPACITY_KW = 20
BASELINE_KW = 2
SLOT = timedelta(minutes=30)
SLOT_COUNT = 12
HISTORICAL_START = datetime(2026, 12, 1, tzinfo=timezone.utc)
HISTORICAL_URL = "https://api.carbonintensity.org.uk/intensity/date/2026-12-01"
HISTORICAL_CSV = Path(__file__).resolve().parents[2] / "data" / "feeder-grid.csv"
SYNTHETIC_INTENSITY = (385, 360, 330, 280, 215, 150, 125, 135, 150, 195, 255, 310)
FEASIBLE = (ScheduleStatus.OPTIMAL, ScheduleStatus.FEASIBLE)
COORDINATOR = MultiUserCoordinator()


def replay_signal() -> tuple[CarbonSignal, dict]:
    start = HISTORICAL_START
    end = start + SLOT_COUNT * SLOT
    if HISTORICAL_CSV.is_file():
        source = "NESO Carbon Intensity API, Great Britain"
        points, _, _ = CSVProvider(CSVConfig(path=str(HISTORICAL_CSV))).get_signal(start, end, 30)
        return CarbonSignal(start=start, end=end, resolution_minutes=30, points=points, source=source), {
            "type": "AVERAGE", "label": source, "url": HISTORICAL_URL,
        }
    source = "Synthetic grid profile"
    points = [CarbonPoint(time=start + i * SLOT, gco2_per_kwh=value, source=source)
              for i, value in enumerate(SYNTHETIC_INTENSITY)]
    return CarbonSignal(start=start, end=end, resolution_minutes=30, points=points, source=source), {
        "type": "SYNTHETIC", "label": source, "url": None,
    }


def replay_request(signal: CarbonSignal, scenario: ReplayCase, fairness: FairnessMode) -> CoordinationRequest:
    deadline = signal.start + timedelta(hours=2 if scenario == "short-deadline" else 6)
    participants = [Participant(id=f"bay-{i}", name=f"Bay {i}") for i in range(1, 7)]
    return CoordinationRequest(
        participants=participants,
        shared_resource=SharedResource(capacity_kw=CAPACITY_KW, timestep_minutes=30),
        jobs=[LoadSpec(
            id=p.id, participant_id=p.id, normalized_name=p.name, category="EV charging",
            job_type=LoadType.DEFERRABLE_ATOMIC, power_kw=8, duration_minutes=60,
            release_at=signal.start, deadline_at=deadline,
        ) for p in participants],
        baseline_kw=[BASELINE_KW] * len(signal.points),
        carbon_resolution_minutes=30,
        fairness_mode=fairness,
        weights=CoordinationWeights(congestion=0, inconvenience=0.5),
        solver_config=SchedulerConfig(time_limit_seconds=2),
    )


def _allocations(result: SchedulerResult) -> dict[str, dict[int, int]]:
    return {job.job_id: {a.slot: a.power_w for a in job.allocations} for job in result.schedule}


def _recover(request: CoordinationRequest, merged: SchedulerInput, solved: SchedulerResult) -> dict:
    before = _allocations(solved)
    started = min(min(slots) for slots in before.values())
    missed = min(job_id for job_id, slots in before.items() if min(slots) == started)
    current = started + 1
    delivered = {job: {s: p for s, p in slots.items() if s < current}
                 for job, slots in before.items() if job != missed}
    states = {job: JobStatus.RUNNING for job, slots in delivered.items() if slots}
    states[missed] = JobStatus.MISSED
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
    if lifted:
        return {**event, "status": "REJECTED", "reason": "Recovery requires moving a committed charge."}
    if repaired.status not in FEASIBLE or not changes:
        return {**event, "status": repaired.status.value, "reason": repaired.reason or "No revised plan was applied."}

    after = {job: {**delivered.get(job, {}), **{s: p for s, p in slots.items() if s >= current}}
             for job, slots in _allocations(repaired).items()}
    if any(after[job] != before[job] for job in frozen):
        raise RuntimeError("Replay changed a committed allocation")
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


@lru_cache(maxsize=8)
def _run_replay(
    scenario: ReplayCase, fairness: FairnessMode, snapshot_version: int | None,
) -> tuple[dict, CoordinationRequest, SchedulerInput, SchedulerResult | None]:
    # The snapshot's modification time keys the cache so installing a local
    # historical series does not require restarting the backend.
    signal, provenance = replay_signal()
    request = replay_request(signal, scenario, fairness)
    horizon = SchedulingHorizon.create(signal.start, signal.end, signal.resolution_minutes)
    independent_request = request.model_copy(update={"coordination_mode": CoordinationMode.INDEPENDENT})
    independent = COORDINATOR.coordinate(independent_request, signal, horizon=horizon)
    coordinated, solved, merged = COORDINATOR.coordinate_detailed(request, signal, horizon=horizon)
    asap = ASAPScheduler().schedule(merged)
    # Coordination totals cover flexible loads only. Use the same boundary
    # for ASAP, whose total emissions normally include the fixed baseline.
    asap_co2 = sum(
        (watts - merged.baseline.at(i)) * horizon.slot_hours * signal.points[i].gco2_per_kwh / 1_000_000
        for i, watts in enumerate(asap.slot_load_w)
    ) if asap.status in FEASIBLE else None
    comparison = {
        "independent": independent.model_dump(mode="json"),
        "coordinated": coordinated.model_dump(mode="json"),
        "asap": {
            "status": asap.status.value,
            "profile_kw": [watts / 1000 for watts in asap.slot_load_w] if asap.status in FEASIBLE else [],
            "co2_kg": asap_co2,
        },
        "solver": solved.solver.model_dump(mode="json") if solved else None,
    }
    diagnostic = None
    if scenario == "short-deadline" and coordinated.status == "INFEASIBLE":
        relaxed = request.model_copy(update={"jobs": [
            job.model_copy(update={"deadline_at": job.deadline_at + timedelta(hours=1)}) for job in request.jobs
        ]})
        retest = COORDINATOR.coordinate(relaxed, signal, horizon=horizon)
        diagnostic = {"available_kwh": (CAPACITY_KW - BASELINE_KW) * 2,
                      "extension_minutes": 60, "retest_status": retest.status}
    payload = {
        "capacity_kw": CAPACITY_KW, "baseline_kw": BASELINE_KW, "slot_minutes": 30,
        "required_kwh": sum(job.power_kw * job.duration_minutes / 60 for job in request.jobs),
        "deadline": request.jobs[0].deadline_at,
        "carbon": provenance,
        "slots": [{"timestamp": p.time, "gco2_per_kwh": p.gco2_per_kwh} for p in signal.points],
        "comparison": comparison, "diagnostic": diagnostic,
        "early_departure": compare_early_departure(merged, asap, solved) if scenario == "shared-feeder" else None,
    }
    return payload, request, merged, solved


def run_replay(scenario: ReplayCase, fairness: FairnessMode, disruption: bool = False) -> dict:
    try:
        snapshot_version = HISTORICAL_CSV.stat().st_mtime_ns
    except FileNotFoundError:
        snapshot_version = None
    payload, request, merged, solved = _run_replay(scenario, fairness, snapshot_version)
    recovery = _recover(request, merged, solved) if disruption and solved is not None else None
    return {**payload, "recovery": recovery}
