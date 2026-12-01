"""Early-departure comparison for the fixed feeder replay."""

from ..domain.loads import LoadType
from ..domain.scaling import CO2_KG_DIVISOR, WMIN_PER_KWH
from ..domain.scheduling import ScheduleStatus, SchedulerConfig, SchedulerInput, SchedulerResult
from .schedulers.cpsat import CPSATScheduler


CHECKPOINT_MINUTES = 120
MINIMUM_KWH = 4
FEASIBLE = (ScheduleStatus.OPTIMAL, ScheduleStatus.FEASIBLE)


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


def _plan(merged: SchedulerInput, result: SchedulerResult, plan_id: str) -> dict:
    slot_minutes = merged.horizon.slot_minutes
    trajectories = {}
    carbon_units = 0
    for job in result.schedule:
        power_by_slot = {a.slot: a.power_w for a in job.allocations}
        energy_wmin = 0
        cumulative = [0.0]
        for slot in range(merged.horizon.slot_count):
            delivered = power_by_slot.get(slot, 0) * slot_minutes
            energy_wmin += delivered
            carbon_units += delivered * merged.carbon.at(slot)
            cumulative.append(energy_wmin / WMIN_PER_KWH)
        trajectories[job.job_id] = cumulative
    return {
        "id": plan_id,
        "status": result.status.value,
        "co2_kg": carbon_units / CO2_KG_DIVISOR if result.status in FEASIBLE else None,
        "charged_kwh_by_bay": trajectories,
        "profile_kw": [watts / 1000 for watts in result.slot_load_w] if result.status in FEASIBLE else [],
    }


def compare_early_departure(merged: SchedulerInput, asap: SchedulerResult, coordinated: SchedulerResult | None) -> dict:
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
    guaranteed = PausableChargingScheduler(minimum_kwh=MINIMUM_KWH).schedule(pausable)
    reference = _plan(pausable, without_minimum, "pausable-reference")
    guarantee = _plan(pausable, guaranteed, "guaranteed")
    checkpoint = CHECKPOINT_MINUTES // merged.horizon.slot_minutes
    if guaranteed.status in FEASIBLE and any(
        trajectory[checkpoint] < MINIMUM_KWH
        for trajectory in guarantee["charged_kwh_by_bay"].values()
    ):
        raise RuntimeError("Feeder replay violated the charging checkpoint")

    plans = [_plan(merged, asap, "asap")]
    if coordinated is not None:
        plans.append(_plan(merged, coordinated, "coordinated"))
    plans.append(guarantee)
    return {
        "checkpoint_minutes": CHECKPOINT_MINUTES,
        "minimum_kwh": MINIMUM_KWH,
        "bays": [job.id for job in merged.jobs],
        "plans": plans,
        "pausable_reference_co2_kg": reference["co2_kg"],
        "guarantee_extra_co2_kg": (
            round(guarantee["co2_kg"] - reference["co2_kg"], 6)
            if guaranteed.status == without_minimum.status == ScheduleStatus.OPTIMAL else None
        ),
    }
