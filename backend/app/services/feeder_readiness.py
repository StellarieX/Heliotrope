"""Early-departure comparison for the fixed feeder replay."""

from typing import Sequence

from ..domain.horizon import SchedulingHorizon
from ..domain.loads import LoadType
from ..domain.scaling import CO2_KG_DIVISOR, WMIN_PER_KWH, to_objective_weight
from ..domain.scheduling import (
    ObjectiveWeights, ScheduleStatus, SchedulerConfig, SchedulerInput, SchedulerResult, TimeOfUseTariff,
)
from .schedulers.cpsat import CPSATScheduler


CHECKPOINT_MINUTES = 120
MINIMUM_KWH = 4
MAX_BAY_POWER_W = 8_000
FRONTIER_SLOT_MINUTES = 15
FEASIBLE = (ScheduleStatus.OPTIMAL, ScheduleStatus.FEASIBLE)


def assert_per_bay_power_limit(
    merged: SchedulerInput,
    allocations_by_job: dict[str, dict[int, int]],
    max_bay_w: int = MAX_BAY_POWER_W,
) -> None:
    """Ensure no bay draws more than its charger rating in any single slot."""
    bay_slot_w: dict[tuple[str, int], int] = {}
    for job in merged.jobs:
        if job.category != "EV charging":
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
        active_by_slot = [[] for _ in range(scheduler_input.horizon.slot_count)]
        for job in scheduler_input.jobs:
            power = ctx["pw_interruptible"][job.id]
            active = ctx["on_interruptible"][job.id]
            for slot in power:
                model.Add(power[slot] == job.max_power_w * active[slot])
                active_by_slot[slot].append(active[slot])
            model.Add(sum(power.values()) * job.slot_minutes == job.energy_required_wmin)
            if self.minimum_kwh:
                before_checkpoint = sum(
                    watts for slot, watts in power.items()
                    if (slot + 1) * job.slot_minutes <= CHECKPOINT_MINUTES
                )
                model.Add(before_checkpoint * job.slot_minutes >= self.minimum_kwh * WMIN_PER_KWH)
        if all(job.max_power_w == MAX_BAY_POWER_W for job in scheduler_input.jobs):
            # Explicit integer packing cuts strengthen the relaxation: 18 kW
            # headroom buys two whole bays even though it fits 2.25 fractionally.
            slot_minutes = scheduler_input.horizon.slot_minutes
            checkpoint_slots = CHECKPOINT_MINUTES // slot_minutes
            slot_limits = [scheduler_input.headroom_w(s) // MAX_BAY_POWER_W for s in range(len(active_by_slot))]
            for limit, active in zip(slot_limits, active_by_slot, strict=True):
                model.Add(sum(active) <= limit)
            if self.minimum_kwh:
                blocks_per_bay = -(-(self.minimum_kwh * WMIN_PER_KWH) // (MAX_BAY_POWER_W * slot_minutes))
                model.AddLinearConstraint(
                    sum(on for active in active_by_slot[:checkpoint_slots] for on in active),
                    blocks_per_bay * len(scheduler_input.jobs), sum(slot_limits[:checkpoint_slots]),
                )

    def _extra_terms(self, model, scheduler_input, ctx) -> list:
        if scheduler_input.tariff is None:
            return []
        # Every on-slot buys the same energy. Raw slot prices can break carbon
        # ties if the entire price term is smaller than a single carbon step.
        prices = scheduler_input.tariff.price_micro_per_kwh
        active = ctx["on_interruptible"]
        max_price_term = sum(prices[slot] for slots in active.values() for slot in slots)
        carbon_step = (
            to_objective_weight(scheduler_input.objective.carbon)
            * MAX_BAY_POWER_W * scheduler_input.horizon.slot_minutes
        )
        if max_price_term >= carbon_step:
            raise RuntimeError("The readiness tariff tie-break would change the carbon optimum")
        return [sum(prices[slot] * on for slots in active.values() for slot, on in slots.items())]


def _pausable(merged: SchedulerInput) -> SchedulerInput:
    jobs = []
    for job in merged.jobs:
        assert job.duration_slots is not None
        jobs.append(job.model_copy(update={
            "job_type": LoadType.DEFERRABLE_INTERRUPTIBLE,
            "duration_slots": None,
            "energy_required_wmin": job.power_w * job.duration_slots * job.slot_minutes,
        }))
    return merged.model_copy(update={"jobs": jobs, "objective": ObjectiveWeights(), "tariff": None})


def compute_readiness_frontier(
    merged: SchedulerInput,
    rates_inr_per_kwh: Sequence[float],
    accounting_intensities: Sequence[float] | None = None,
) -> dict | None:
    """Minimize charging carbon at each Hour 2 floor on the shared feeder."""
    horizon = merged.horizon
    factor = horizon.slot_minutes // FRONTIER_SLOT_MINUTES

    def expand(values):
        return [value for value in values for _ in range(factor)]

    pausable = _pausable(merged)
    rates = expand(rates_inr_per_kwh)
    quarter_hour = pausable.model_copy(update={
        "horizon": SchedulingHorizon.create(horizon.start, horizon.end, FRONTIER_SLOT_MINUTES),
        "jobs": [job.model_copy(update={
            "release_slot": job.release_slot * factor,
            "deadline_slot": job.deadline_slot * factor,
            "slot_minutes": FRONTIER_SLOT_MINUTES,
        }) for job in pausable.jobs],
        "baseline": merged.baseline.model_copy(update={"power_w": expand(merged.baseline.power_w)}),
        "carbon": merged.carbon.model_copy(update={"gco2_per_kwh": expand(merged.carbon.gco2_per_kwh)}),
        "tariff": TimeOfUseTariff(price_micro_per_kwh=[int(round(rate * 1_000_000)) for rate in rates]),
    })
    intensities = None if accounting_intensities is None else expand(accounting_intensities)
    headroom = [quarter_hour.headroom_w(slot) for slot in range(CHECKPOINT_MINUTES // FRONTIER_SLOT_MINUTES)]
    continuous_kwh = sum(headroom) * FRONTIER_SLOT_MINUTES / WMIN_PER_KWH
    discrete_kwh = sum(watts // MAX_BAY_POWER_W * MAX_BAY_POWER_W for watts in headroom) * FRONTIER_SLOT_MINUTES / WMIN_PER_KWH
    points = []
    zero_floor_co2: float | None = None
    for floor in (0, 2, 4, 6, 8):
        result = PausableChargingScheduler(minimum_kwh=floor).schedule(quarter_hour)
        if result.status not in (*FEASIBLE, ScheduleStatus.INFEASIBLE):
            return None
        co2 = cost = stranded = extra = None
        if result.status in FEASIBLE:
            plan = _plan(quarter_hour, result, "frontier", rates, intensities)
            co2, cost = plan["co2_kg"], plan["cost_inr"]
            stranded = plan["stranded_bays_at_checkpoint"]
            if floor == 0:
                zero_floor_co2 = co2
            if co2 is not None and zero_floor_co2 is not None:
                extra = round(co2 - zero_floor_co2, 6)
        points.append({
            "min_kwh_by_hr2": floor, "status": result.status.value,
            "co2_kg": co2, "cost_inr": cost, "stranded_bays_at_hr2": stranded,
            "extra_co2_vs_zero_kg": extra,
            "marginal_gco2_per_kwh_floor": round(extra * 1000 / floor, 1) if floor and extra is not None else None,
            "continuous_energy_fits": len(merged.jobs) * floor <= continuous_kwh,
        })
    feasible_floors = [p["min_kwh_by_hr2"] for p in points if p["status"] in ("OPTIMAL", "FEASIBLE")]
    cliff_floor = next((p["min_kwh_by_hr2"] for p in points if p["status"] == "INFEASIBLE"), None)
    if not feasible_floors or cliff_floor is None:
        return None
    return {
        "points": points,
        "max_feasible_kwh": max(feasible_floors),
        "discrete_cliff_kwh": cliff_floor,
        "discrete_usable_kwh_hr2": discrete_kwh,
        "continuous_headroom_kwh_hr2": continuous_kwh,
        "packing_note": f"Only two 8 kW bays fit per slot, yielding {discrete_kwh:g} kWh by Hour 2. Six 6 kWh floors require {continuous_kwh:g} kWh.",
    }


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
    pausable = _pausable(merged)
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
