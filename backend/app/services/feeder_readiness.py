"""Early-departure comparison for the fixed feeder replay."""

from typing import Sequence

from ..domain.loads import LoadType
from ..domain.scaling import CO2_KG_DIVISOR, WMIN_PER_KWH
from ..domain.scheduling import ScheduleStatus, SchedulerConfig, SchedulerInput, SchedulerResult
from .schedulers.cpsat import CPSATScheduler


CHECKPOINT_MINUTES = 120
MINIMUM_KWH = 4
MAX_BAY_POWER_W = 8_000
FEASIBLE = (ScheduleStatus.OPTIMAL, ScheduleStatus.FEASIBLE)


def assert_per_bay_power_limit(
    merged: SchedulerInput,
    allocations_by_job: dict[str, dict[int, int]],
    max_bay_w: int = MAX_BAY_POWER_W,
) -> None:
    """Ensure no bay draws more than its charger rating in any single slot."""
    bay_slot_w: dict[tuple[str, int], int] = {}
    for job in merged.jobs:
        if job.job_type is LoadType.FIXED:
            continue
        bay_id = job.participant_id or job.id
        for slot, power_w in allocations_by_job.get(job.id, {}).items():
            if power_w <= 0:
                continue
            key = (bay_id, slot)
            bay_slot_w[key] = bay_slot_w.get(key, 0) + power_w
            if bay_slot_w[key] > max_bay_w:
                raise RuntimeError(
                    f"Bay {bay_id} drew {bay_slot_w[key] / 1000:.1f} kW in slot {slot}, "
                    f"exceeding the {max_bay_w / 1000:.1f} kW single-bay limit"
                )


def charging_cost_inr(
    profile_kw: Sequence[float],
    baseline_kw: float,
    rates_inr_per_kwh: Sequence[float],
    slot_minutes: int,
) -> float:
    """Charging-only electricity cost in INR (excludes fixed background demand)."""
    slot_hours = slot_minutes / 60.0
    total = sum(
        max(0.0, kw - baseline_kw) * slot_hours * rate
        for kw, rate in zip(profile_kw, rates_inr_per_kwh, strict=True)
    )
    return round(total, 2)


class PausableChargingScheduler(CPSATScheduler):
    """Charge at rated power in whole slots with an optional per-job checkpoint."""

    def __init__(self, minimum_kwh: int) -> None:
        super().__init__(config=SchedulerConfig(time_limit_seconds=2))
        self.minimum_kwh = minimum_kwh

    def _extra_constraints(self, model, scheduler_input, ctx) -> None:
        for job in scheduler_input.jobs:
            power = ctx["pw_interruptible"][job.id]
            active = ctx["on_interruptible"][job.id]
            for slot in power:
                model.Add(power[slot] == job.max_power_w * active[slot])
            model.Add(sum(power.values()) * job.slot_minutes == job.energy_required_wmin)
            if self.minimum_kwh:
                before_checkpoint = sum(
                    watts for slot, watts in power.items()
                    if (slot + 1) * job.slot_minutes <= CHECKPOINT_MINUTES
                )
                model.Add(before_checkpoint * job.slot_minutes >= self.minimum_kwh * WMIN_PER_KWH)


def _plan(
    merged: SchedulerInput,
    result: SchedulerResult,
    plan_id: str,
    rates_inr_per_kwh: Sequence[float] | None = None,
    accounting_intensities: Sequence[float] | None = None,
) -> dict:
    slot_minutes = merged.horizon.slot_minutes
    participant_of = {job.id: (job.participant_id or job.id) for job in merged.jobs}
    bays = list(dict.fromkeys(participant_of[job.id] for job in merged.jobs))
    bay_slot_power: dict[str, dict[int, int]] = {bay_id: {} for bay_id in bays}
    allocs_by_job: dict[str, dict[int, int]] = {}
    for job in result.schedule:
        bay_id = participant_of.get(job.job_id, job.job_id)
        slots_map = bay_slot_power.setdefault(bay_id, {})
        job_map = allocs_by_job.setdefault(job.job_id, {})
        for alloc in job.allocations:
            if alloc.power_w > 0:
                slots_map[alloc.slot] = slots_map.get(alloc.slot, 0) + alloc.power_w
                job_map[alloc.slot] = alloc.power_w

    if result.status in FEASIBLE:
        assert_per_bay_power_limit(merged, allocs_by_job)

    trajectories: dict[str, list[float]] = {}
    carbon = merged.carbon.gco2_per_kwh if accounting_intensities is None else accounting_intensities
    carbon_units = 0.0
    for bay_id in bays:
        power_by_slot = bay_slot_power.get(bay_id, {})
        energy_wmin = 0
        cumulative = [0.0]
        for slot in range(merged.horizon.slot_count):
            delivered = power_by_slot.get(slot, 0) * slot_minutes
            energy_wmin += delivered
            carbon_units += delivered * carbon[slot]
            cumulative.append(energy_wmin / WMIN_PER_KWH)
        trajectories[bay_id] = cumulative

    profile_kw = [watts / 1000 for watts in result.slot_load_w] if result.status in FEASIBLE else []
    cost_inr = (
        round(
            sum(
                max(0.0, (result.slot_load_w[s] - merged.baseline.at(s)) / 1000.0)
                * (slot_minutes / 60.0)
                * rates_inr_per_kwh[s]
                for s in range(merged.horizon.slot_count)
            ),
            2,
        )
        if profile_kw and rates_inr_per_kwh is not None
        else None
    )
    checkpoint = CHECKPOINT_MINUTES // slot_minutes
    at_checkpoint = {
        bay_id: traj[checkpoint]
        for bay_id, traj in trajectories.items()
        if len(traj) > checkpoint
    }
    stranded = sum(1 for value in at_checkpoint.values() if value < MINIMUM_KWH)
    return {
        "id": plan_id,
        "status": result.status.value,
        "co2_kg": carbon_units / CO2_KG_DIVISOR if result.status in FEASIBLE else None,
        "cost_inr": cost_inr,
        "charged_kwh_by_bay": trajectories,
        "at_checkpoint_kwh_by_bay": at_checkpoint,
        "min_kwh_at_checkpoint": min(at_checkpoint.values()) if at_checkpoint else None,
        "stranded_bays_at_checkpoint": stranded if at_checkpoint else None,
        "profile_kw": profile_kw,
    }


def compare_early_departure(
    merged: SchedulerInput,
    asap: SchedulerResult,
    coordinated: SchedulerResult | None,
    *,
    merged_guaranteed: SchedulerInput | None = None,
    guaranteed: SchedulerResult | None = None,
    rates_inr_per_kwh: Sequence[float] | None = None,
    accounting_intensities: Sequence[float] | None = None,
) -> dict:
    jobs = []
    for job in merged.jobs:
        assert job.duration_slots is not None
        jobs.append(job.model_copy(update={
            "job_type": LoadType.DEFERRABLE_INTERRUPTIBLE,
            "duration_slots": None,
            "energy_required_wmin": job.power_w * job.duration_slots * job.slot_minutes,
        }))
    pausable = merged.model_copy(update={"jobs": jobs})
    without_minimum = PausableChargingScheduler(minimum_kwh=0).schedule(pausable)
    reference = _plan(pausable, without_minimum, "pausable-reference", rates_inr_per_kwh, accounting_intensities)

    if merged_guaranteed is not None and guaranteed is not None:
        guarantee = _plan(merged_guaranteed, guaranteed, "guaranteed", rates_inr_per_kwh, accounting_intensities)
        guarantee_status = guaranteed.status
    else:
        guaranteed_pausable = PausableChargingScheduler(minimum_kwh=MINIMUM_KWH).schedule(pausable)
        guarantee = _plan(pausable, guaranteed_pausable, "guaranteed", rates_inr_per_kwh, accounting_intensities)
        guarantee_status = guaranteed_pausable.status

    checkpoint = CHECKPOINT_MINUTES // merged.horizon.slot_minutes
    if guarantee_status in FEASIBLE and any(
        trajectory[checkpoint] < MINIMUM_KWH
        for trajectory in guarantee["charged_kwh_by_bay"].values()
    ):
        raise RuntimeError("Feeder replay violated the charging checkpoint")

    asap_plan = _plan(merged, asap, "asap", rates_inr_per_kwh, accounting_intensities)
    plans = [asap_plan]
    if coordinated is not None:
        plans.append(_plan(merged, coordinated, "coordinated", rates_inr_per_kwh, accounting_intensities))
    plans.append(guarantee)

    extra_co2 = (
        round(guarantee["co2_kg"] - reference["co2_kg"], 6)
        if guarantee_status == without_minimum.status == ScheduleStatus.OPTIMAL
        and guarantee["co2_kg"] is not None
        and reference["co2_kg"] is not None
        else None
    )
    saved_vs_asap_co2 = (
        round(asap_plan["co2_kg"] - guarantee["co2_kg"], 6)
        if asap_plan["co2_kg"] is not None and guarantee["co2_kg"] is not None
        else None
    )
    saved_vs_asap_inr = (
        round(asap_plan["cost_inr"] - guarantee["cost_inr"], 2)
        if asap_plan["cost_inr"] is not None and guarantee["cost_inr"] is not None
        else None
    )
    return {
        "checkpoint_minutes": CHECKPOINT_MINUTES,
        "minimum_kwh": MINIMUM_KWH,
        "bays": [job.id for job in merged.jobs],
        "plans": plans,
        "pausable_reference_co2_kg": reference["co2_kg"],
        "guarantee_extra_co2_kg": extra_co2,
        "carbon_cost_of_readiness_kg": extra_co2,
        "co2_saved_vs_asap_kg": saved_vs_asap_co2,
        "cost_saved_vs_asap_inr": saved_vs_asap_inr,
    }
