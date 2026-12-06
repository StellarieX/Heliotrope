"""Bounded feeder scenarios using verified grid data and receding-horizon recovery."""

import csv
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from http.client import IncompleteRead
from io import StringIO
import json
import math
from os import environ
from pathlib import Path
import threading
import time
from typing import Literal
from urllib.request import Request, urlopen

import httpx

from ..domain.carbon import CarbonPoint, CarbonSignal, Quality, SignalType
from ..domain.coordination import (
    CoordinationMode, CoordinationRequest, CoordinationResult, CoordinationWeights, FairnessMode, Participant, SharedResource,
)
from ..domain.execution import JobStatus
from ..domain.horizon import SchedulingHorizon
from ..domain.loads import LoadSpec, LoadType, ThermalSpec
from ..domain.scheduling import ScheduleStatus, SchedulerConfig, SchedulerInput, SchedulerResult, TimeOfUseTariff
from .carbon_provider import ProviderNotAvailable
from .coordinated_cpsat import CoordinatedCPSATScheduler
from .coordinator import MultiUserCoordinator
from .feeder_readiness import (
    CHECKPOINT_MINUTES,
    assert_per_bay_power_limit,
    charging_cost_inr,
    compare_early_departure,
    compute_readiness_frontier,
)
from .feeder_snapshot import live_meta_path, publish_snapshot, read_snapshot
from .providers.csv_provider import CSVConfig, CSVProvider
from .receding import RecedingHorizon, RemainingInfeasible, freeze_commitment
from .schedulers.asap import ASAPScheduler


ReplayCase = Literal["shared-feeder", "short-deadline", "campus-microgrid"]
ReplayObjective = Literal["carbon", "balanced", "cost"]
GridSource = Literal["live", "audited", "india"]
CAPACITY_KW = 20
BASELINE_KW = 2
CAMPUS_CAPACITY_KW = 25
CAMPUS_BASELINE_KW = 3
CAMPUS_THERMAL_MIN_C = 45.0
CAMPUS_THERMAL_MAX_C = 60.0
# A 1 INR/kWh price change counts as 5 gCO2/kWh for Balanced and 500 for Cost.
OBJECTIVE_COST_WEIGHT: dict[ReplayObjective, float] = {"carbon": 0, "balanced": 5e-6, "cost": 5e-4}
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
INDIA_CSV = AUDITED_CSV.with_name("feeder-grid-in-we.csv")
INDIA_ZONE = "IN-WE"
INDIA_SOURCE = "Electricity Maps, India Western Grid (IN-WE)"
INDIA_URL = f"https://app.electricitymaps.com/zone/{INDIA_ZONE}"
INDIA_HISTORY_URL = f"https://api.electricitymaps.com/v3/carbon-intensity/history?zone={INDIA_ZONE}"
INDIA_GRANULARITY_MINUTES = {"hourly": 60, "30_minutes": 30, "15_minutes": 15}
INDIA_CSV_COLUMNS = ("timestamp", "carbon_intensity_gco2_per_kwh", "is_estimated")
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


class CampusChargingScheduler(CoordinatedCPSATScheduler):
    """Campus EVs deliver exactly their requested energy in rated-power slots."""

    def _extra_constraints(self, model, scheduler_input, ctx) -> None:
        super()._extra_constraints(model, scheduler_input, ctx)
        for job in scheduler_input.jobs:
            if job.job_type is not LoadType.DEFERRABLE_INTERRUPTIBLE:
                continue
            power = ctx["pw_interruptible"][job.id]
            active = ctx["on_interruptible"][job.id]
            for slot, watts in power.items():
                model.Add(watts == job.max_power_w * active[slot])
            model.Add(sum(power.values()) * job.slot_minutes == job.energy_required_wmin)


CAMPUS_COORDINATOR = MultiUserCoordinator(CampusChargingScheduler)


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


def _utc_timestamp(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        raise ValueError("Feeder snapshot timestamps must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def _valid_intensity(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return value >= 0 and (isinstance(value, int) or math.isfinite(value))


def _parse_neso_rows(rows: list[dict], start: datetime, *, actuals_only: bool = False) -> list[CarbonPoint]:
    by_slot: dict[datetime, tuple[int, bool]] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("from"), str):
            continue
        slot_ts = _utc_timestamp(row["from"].strip())
        intensity = row.get("intensity")
        if not isinstance(intensity, dict):
            continue
        actual = intensity.get("actual")
        forecast = intensity.get("forecast")
        if _valid_intensity(actual):
            by_slot[slot_ts] = (int(round(actual)), False)
        elif not actuals_only and _valid_intensity(forecast) and slot_ts not in by_slot:
            by_slot[slot_ts] = (int(round(forecast)), True)

    points: list[CarbonPoint] = []
    for i in range(SLOT_COUNT):
        slot_ts = start + i * SLOT
        entry = by_slot.get(slot_ts)
        if entry is None:
            requirement = "actual intensity for slot" if actuals_only else "slot"
            raise ValueError(f"NESO response missing {requirement} {slot_ts.isoformat()}")
        value, is_forecast = entry
        points.append(
            CarbonPoint(
                time=slot_ts,
                gco2_per_kwh=value,
                signal_type=SignalType.AVERAGE,
                quality=Quality.ESTIMATED if is_forecast else Quality.MEASURED,
                is_forecast=is_forecast,
                source=AUDITED_SOURCE if actuals_only else LIVE_SOURCE,
            )
        )
    return points


def _persist_snapshot(csv_path: Path, points: list[CarbonPoint], meta: dict) -> bool:
    with StringIO(newline="") as csv_text:
        writer = csv.writer(csv_text, lineterminator="\n")
        writer.writerow(("timestamp", "carbon_intensity_gco2_per_kwh", "is_forecast"))
        writer.writerows(
            (point.time.isoformat(), int(round(point.gco2_per_kwh)), str(point.is_forecast).lower())
            for point in points
        )
        data = csv_text.getvalue().encode("utf-8")
    return publish_snapshot(csv_path, data, meta)


def _load_verified_disk_snapshot(
    csv_path: Path,
    *,
    prov_type: Literal["CACHED", "AUDITED"],
    source_label: str,
) -> tuple[CarbonSignal, dict] | None:
    published = read_snapshot(csv_path)
    if published is None:
        return None
    data, meta = published
    try:
        raw_start = meta["start"]
        fetched_at = meta["fetched_at"]
        snap_start = _utc_timestamp(raw_start)
        _utc_timestamp(fetched_at)
        if snap_start.minute % 30 or snap_start.second or snap_start.microsecond:
            return None
        audited = prov_type == "AUDITED"
        if audited and snap_start != AUDITED_START:
            return None
        end = snap_start + SLOT_COUNT * SLOT
        expected_url = AUDITED_URL if audited else live_neso_url(snap_start)
        url = meta.get("url", expected_url)
        if url != expected_url:
            return None

        rows = csv.DictReader(StringIO(data.decode("utf-8"), newline=""), strict=True)
        headers = rows.fieldnames or []
        if not {"timestamp", "carbon_intensity_gco2_per_kwh"}.issubset(headers):
            return None
        forecast_known = "is_forecast" in headers
        if audited and not forecast_known:
            return None

        by_slot = {}
        for row in rows:
            timestamp = _utc_timestamp(row["timestamp"])
            value = float(row["carbon_intensity_gco2_per_kwh"])
            status = row.get("is_forecast")
            if timestamp in by_slot or not _valid_intensity(value):
                return None
            if forecast_known and status not in ("true", "false"):
                return None
            if audited and status != "false":
                return None
            is_forecast = status != "false"
            by_slot[timestamp] = CarbonPoint(
                time=timestamp,
                gco2_per_kwh=value,
                signal_type=SignalType.AVERAGE,
                quality=Quality.ESTIMATED if is_forecast else Quality.MEASURED,
                is_forecast=is_forecast,
                source=source_label,
            )
        points = [by_slot[snap_start + i * SLOT] for i in range(SLOT_COUNT)]
    except (ValueError, TypeError, KeyError, OverflowError, csv.Error):
        return None
    provenance = {
        "type": prov_type,
        "label": source_label,
        "url": url,
        "fetched_at": fetched_at,
        "window_start": snap_start.isoformat(),
        "window_end": end.isoformat(),
    }
    if not forecast_known:
        provenance["forecast_status"] = "unknown"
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
    )


def fetch_audited_snapshot(csv_path: Path = AUDITED_CSV) -> tuple[CarbonSignal, dict]:
    """Fetch the historical Dec 1, 2026 NESO actuals and persist with a SHA-256 sidecar."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    rows = _fetch_neso_rows(AUDITED_URL)
    points = _parse_neso_rows(rows, AUDITED_START, actuals_only=True)
    _persist_snapshot(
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


def _india_window(payload: object) -> tuple[datetime, str, list[tuple[float, bool]]]:
    if not isinstance(payload, dict) or payload.get("zone", INDIA_ZONE) != INDIA_ZONE:
        raise ValueError(f"Electricity Maps history must be for {INDIA_ZONE}")
    history = payload.get("history")
    if not isinstance(history, list) or not history:
        raise ValueError("Electricity Maps response has no history")

    granularities = set()
    if "temporalGranularity" in payload:
        granularities.add(payload["temporalGranularity"])
    by_time: dict[datetime, tuple[float, bool]] = {}
    seen = set()
    for row in history:
        if not isinstance(row, dict) or not isinstance(row.get("datetime"), str):
            continue
        if row.get("zone", INDIA_ZONE) != INDIA_ZONE:
            raise ValueError(f"Electricity Maps history contains a zone other than {INDIA_ZONE}")
        if "temporalGranularity" in row:
            granularities.add(row["temporalGranularity"])
        stamp = _utc_timestamp(row["datetime"])
        if stamp in seen:
            raise ValueError(f"Electricity Maps history repeats {stamp.isoformat()}")
        seen.add(stamp)
        value, estimated = row.get("carbonIntensity"), row.get("isEstimated")
        if _valid_intensity(value) and isinstance(estimated, bool):
            by_time[stamp] = (float(value), estimated)

    if len(granularities) > 1:
        raise ValueError("Electricity Maps history contains mixed temporal granularities")
    if granularities:
        granularity = granularities.pop()
    elif any(stamp.minute % 30 for stamp in seen):
        granularity = "15_minutes"
    elif any(stamp.minute for stamp in seen):
        granularity = "30_minutes"
    else:
        granularity = "hourly"
    if granularity not in INDIA_GRANULARITY_MINUTES:
        raise ValueError("Electricity Maps history must be hourly, 30-minute or 15-minute data")

    native_minutes = INDIA_GRANULARITY_MINUTES[granularity]
    hour_aligned = native_minutes == 60
    starts = (
        stamp for stamp in by_time
        if stamp.minute % (60 if hour_aligned else 30) == 0 and not (stamp.second or stamp.microsecond)
    )
    # Prefer the latest complete local morning, then the latest complete window.
    morning_minute = 0 if hour_aligned else 30
    native_step = timedelta(minutes=native_minutes)
    candidates = sorted(
        starts,
        key=lambda stamp: (stamp.hour == 0 and stamp.minute == morning_minute, stamp),
        reverse=True,
    )
    for start in candidates:
        if all(start + i * native_step in by_time for i in range(360 // native_minutes)):
            return start, granularity, [
                by_time[start + ((i * 30) // native_minutes) * native_step]
                for i in range(SLOT_COUNT)
            ]
    raise ValueError("Electricity Maps history has no contiguous six-hour window of valid readings")


def _load_verified_india_snapshot(csv_path: Path) -> tuple[CarbonSignal, dict] | None:
    published = read_snapshot(csv_path)
    if published is None:
        return None
    data, meta = published
    try:
        start = _utc_timestamp(meta["window_start"])
        end = _utc_timestamp(meta["window_end"])
        _utc_timestamp(meta["fetched_at"])
        granularity = meta["temporal_granularity"]
        if (
            meta["source"] != INDIA_SOURCE
            or meta["url"] != INDIA_URL
            or meta["zone"] != INDIA_ZONE
            or meta["date"] != start.astimezone(IST).date().isoformat()
            or granularity not in INDIA_GRANULARITY_MINUTES
            or type(meta["any_estimated"]) is not bool
            or start.minute % (60 if granularity == "hourly" else 30)
            or start.second or start.microsecond
            or end != start + SLOT_COUNT * SLOT
        ):
            return None

        rows = csv.DictReader(StringIO(data.decode("utf-8"), newline=""), strict=True)
        if tuple(rows.fieldnames or ()) != INDIA_CSV_COLUMNS:
            return None
        estimates = {}
        for row in rows:
            stamp = _utc_timestamp(row["timestamp"])
            estimated = row["is_estimated"]
            if stamp in estimates or None in row or estimated not in ("true", "false"):
                return None
            estimates[stamp] = estimated == "true"
        if len(estimates) != SLOT_COUNT or any(estimates.values()) != meta["any_estimated"]:
            return None
        points, _, _ = CSVProvider(CSVConfig(str(csv_path))).get_signal(start, end, 30, verified_data=data)
        if granularity == "hourly" and any(
            (first.gco2_per_kwh, estimates[first.time]) != (second.gco2_per_kwh, estimates[second.time])
            for first, second in zip(points[::2], points[1::2], strict=True)
        ):
            return None
        for point in points:
            point.source = INDIA_SOURCE
            point.quality = Quality.ESTIMATED if estimates[point.time] else Quality.MEASURED
    except (ValueError, TypeError, KeyError, OverflowError, csv.Error):
        return None

    provenance = {
        **{field: meta[field] for field in (
            "source", "zone", "url", "date", "window_start", "window_end",
            "fetched_at", "temporal_granularity", "any_estimated", "sha256",
        )},
        "type": "AUDITED",
        "label": INDIA_SOURCE,
    }
    return CarbonSignal(start=start, end=end, resolution_minutes=30, points=points, source=INDIA_SOURCE), provenance


def fetch_india_snapshot(csv_path: Path = INDIA_CSV) -> tuple[CarbonSignal, dict]:
    """Store one verified Electricity Maps history window for India Western Grid."""
    key = environ.get("ELECTRICITY_MAPS_API_KEY", "").strip()
    if not key:
        raise ProviderNotAvailable("Set ELECTRICITY_MAPS_API_KEY in your shell, then rerun fetch_feeder_grid.py --source india.")
    try:
        response = httpx.get(INDIA_HISTORY_URL, headers={"auth-token": key}, timeout=15)
        response.raise_for_status()
        start, granularity, readings = _india_window(response.json())
    except httpx.HTTPStatusError as exc:
        raise ProviderNotAvailable(f"Electricity Maps returned HTTP {exc.response.status_code} for {INDIA_ZONE}.") from exc
    except httpx.RequestError as exc:
        raise ProviderNotAvailable(f"Electricity Maps request failed for {INDIA_ZONE}: {exc}") from exc
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise ProviderNotAvailable(f"Electricity Maps returned invalid history for {INDIA_ZONE}: {exc}") from exc

    end = start + SLOT_COUNT * SLOT
    fetched_at = datetime.now(timezone.utc)
    with StringIO(newline="") as csv_text:
        writer = csv.writer(csv_text, lineterminator="\n")
        writer.writerow(INDIA_CSV_COLUMNS)
        writer.writerows(
            ((start + i * SLOT).isoformat(), value, str(estimated).lower())
            for i, (value, estimated) in enumerate(readings)
        )
        data = csv_text.getvalue().encode("utf-8")
    publish_snapshot(csv_path, data, {
        "source": INDIA_SOURCE,
        "zone": INDIA_ZONE,
        "url": INDIA_URL,
        "date": start.astimezone(IST).date().isoformat(),
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "fetched_at": fetched_at.isoformat(),
        "temporal_granularity": granularity,
        "any_estimated": any(estimated for _, estimated in readings),
    })
    loaded = _load_verified_india_snapshot(csv_path)
    if loaded is None:
        raise ProviderNotAvailable("India Western Grid snapshot could not be verified after writing.")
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


def replay_signal(source: GridSource = "live", *, refresh: bool = False) -> tuple[CarbonSignal, dict]:
    if source == "india":
        india = _load_verified_india_snapshot(INDIA_CSV)
        if india is None:
            raise ProviderNotAvailable(
                "India Western Grid (IN-WE) snapshot is missing or failed verification. "
                "Set ELECTRICITY_MAPS_API_KEY and run fetch_feeder_grid.py --source india."
            )
        return india
    if source == "audited":
        audited = _load_verified_audited_snapshot(AUDITED_CSV)
        if audited is None:
            raise ProviderNotAvailable(
                "Audited Dec 1 NESO snapshot is missing, unclassified or failed verification. Run fetch_feeder_grid.py --source audited."
            )
        return audited

    global _live_cache
    with _live_cache_lock:
        start = _current_slot_start()
        now_mono = time.monotonic()
        if _live_cache is not None and not refresh:
            cached_start, cached_at_mono, cached_signal, cached_prov = _live_cache
            if cached_start == start and (now_mono - cached_at_mono) < LIVE_CACHE_TTL_SECONDS:
                return cached_signal, cached_prov
        signal, provenance = _refresh_live_signal(start, require_write=refresh)
        if provenance["type"] == "LIVE":
            _live_cache = (start, time.monotonic(), signal, provenance)
        return signal, provenance


def _refresh_live_signal(start: datetime, *, require_write: bool) -> tuple[CarbonSignal, dict]:
    end = start + SLOT_COUNT * SLOT
    url = live_neso_url(start)
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        rows = _fetch_neso_rows(url)
        points = _parse_neso_rows(rows, start)
        signal = CarbonSignal(start=start, end=end, resolution_minutes=30, points=points, source=LIVE_SOURCE)
    except (OSError, IncompleteRead, ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        cached = _load_verified_cached_snapshot(LIVE_CSV)
        if cached is not None:
            return cached
        raise ProviderNotAvailable(
            f"Live NESO carbon intensity could not be fetched and no verified real snapshot is available ({exc})."
        ) from exc

    try:
        saved = _persist_snapshot(
            LIVE_CSV,
            points,
            {"source": LIVE_SOURCE, "url": url, "start": start.isoformat(), "fetched_at": fetched_at},
        )
        if require_write and not saved:
            cached = _load_verified_cached_snapshot(LIVE_CSV)
            if cached is not None:
                return cached
            raise ProviderNotAvailable("A newer live snapshot exists but could not be verified.")
    except OSError:
        if require_write:
            raise
    provenance = {
        "type": "LIVE",
        "label": LIVE_SOURCE,
        "url": url,
        "fetched_at": fetched_at,
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
    }
    return signal, provenance


def replay_request(
    signal: CarbonSignal,
    scenario: ReplayCase,
    fairness: FairnessMode,
    *,
    guarantee: bool = False,
    objective: ReplayObjective = "carbon",
) -> CoordinationRequest:
    deadline = signal.start + timedelta(hours=2 if scenario == "short-deadline" else 6)
    checkpoint = signal.start + timedelta(minutes=CHECKPOINT_MINUTES)
    campus = scenario == "campus-microgrid"
    participants = [
        Participant(id=f"{'ev-bay' if campus else 'bay'}-{i}", name=f"{'EV bay' if campus else 'Bay'} {i}")
        for i in range(1, 3 if campus else 7)
    ]
    # Disjoint stages prevent a bay from running both halves in the same slot.
    stages = (
        [("-floor", " (Hr 2 floor)", signal.start, checkpoint, 30),
         ("-flex", " (Flex)", checkpoint, deadline, 30)]
        if guarantee and scenario != "short-deadline"
        else [("", "", signal.start, deadline, 60)]
    )
    jobs = []
    for p in participants:
        for suffix, label, release, end, minutes in stages:
            jobs.append(LoadSpec(
                id=p.id + suffix, participant_id=p.id, normalized_name=p.name + label,
                category="EV charging", power_kw=8, release_at=release, deadline_at=end,
                job_type=LoadType.DEFERRABLE_INTERRUPTIBLE if campus else LoadType.DEFERRABLE_ATOMIC,
                duration_minutes=None if campus else minutes,
                energy_required_kwh=8 * minutes / 60 if campus else None,
                min_chunk_minutes=minutes if campus else None,
            ))
    if campus:
        campus_jobs = _campus_jobs(signal.start, deadline)
        jobs.extend(campus_jobs)
        participants.extend(Participant(id=job.id, name=job.normalized_name) for job in campus_jobs)
    rates = [mperc_tod_rate_and_band(point.time)[0] for point in signal.points]
    return CoordinationRequest(
        participants=participants,
        shared_resource=SharedResource(capacity_kw=CAMPUS_CAPACITY_KW if campus else CAPACITY_KW, timestep_minutes=30),
        jobs=jobs,
        baseline_kw=[] if campus else [BASELINE_KW] * len(signal.points),
        carbon_resolution_minutes=30,
        fairness_mode=fairness,
        weights=CoordinationWeights(congestion=0, inconvenience=0.5, cost=OBJECTIVE_COST_WEIGHT[objective]),
        tariff=TimeOfUseTariff(price_micro_per_kwh=[int(round(rate * 1_000_000)) for rate in rates]),
        solver_config=SchedulerConfig(time_limit_seconds=2),
    )


def _campus_jobs(start: datetime, deadline: datetime) -> list[LoadSpec]:
    # Effective half-hour heat loss includes hot-water draw. Both tank banks
    # start near their comfort floor after morning use.
    thermal = ThermalSpec(
        a=0.98, b=0.14, c=0.5, max_power_kw=3, resolution_minutes=30,
        temperature_initial_c=45.01, temperature_min_c=CAMPUS_THERMAL_MIN_C + 0.001,
        temperature_max_c=CAMPUS_THERMAL_MAX_C - 0.001,
    )
    jobs = [LoadSpec(
        id=f"geyser-{wing}", participant_id=f"geyser-{wing}", normalized_name=f"{wing.title()} geyser bank",
        category="Water heating", job_type=LoadType.THERMAL, thermal=thermal,
        release_at=start, deadline_at=deadline,
    ) for wing in ("north", "south")]
    jobs.extend(LoadSpec(
        id=job_id, participant_id=job_id, normalized_name=name, category=category,
        job_type=LoadType.DEFERRABLE_ATOMIC, power_kw=power, duration_minutes=60,
        release_at=start, deadline_at=deadline,
    ) for job_id, name, category, power in (
        ("water-pump", "Water pump", "Pumping", 4),
        ("hostel-laundry", "Hostel laundry", "Laundry", 2),
    ))
    jobs.append(LoadSpec(
        id="lighting-lifts", participant_id="lighting-lifts", normalized_name="Lighting and lifts",
        category="Always-on", job_type=LoadType.FIXED, power_kw=CAMPUS_BASELINE_KW,
        release_at=start, deadline_at=deadline,
    ))
    return jobs


def _verify_campus_dispatch(result: CoordinationResult, *, independent: bool = False) -> None:
    peak_kw = result.metrics.peak_kw
    if independent:
        if peak_kw is None or peak_kw <= CAMPUS_CAPACITY_KW:
            raise RuntimeError("Independent campus dispatch did not demonstrate feeder overload")
    elif peak_kw is None or peak_kw > CAMPUS_CAPACITY_KW:
        raise RuntimeError("Coordinated campus dispatch exceeded feeder capacity")
    for job in result.jobs:
        if job.load_type is LoadType.DEFERRABLE_INTERRUPTIBLE:
            expected_kwh = 4 if job.job_id.endswith(("-floor", "-flex")) else 8
            if job.energy_kwh != expected_kwh:
                raise RuntimeError(f"Campus EV dispatch changed the energy target for {job.job_id}")
        if job.load_type is LoadType.THERMAL and (
            job.thermal_trajectory_c is None
            or len(job.thermal_trajectory_c) != SLOT_COUNT + 1
            or not all(CAMPUS_THERMAL_MIN_C < t < CAMPUS_THERMAL_MAX_C for t in job.thermal_trajectory_c)
        ):
            raise RuntimeError(f"Campus dispatch violated the thermal comfort band for {job.job_id}")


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
    objective: ReplayObjective,
    points_key: tuple[tuple[str, float, bool, Quality], ...],
    provenance_items: tuple[tuple[str, str | bool | None], ...],
) -> tuple[dict, CoordinationRequest, SchedulerInput, SchedulerResult | None]:
    provenance = dict(provenance_items)
    source = provenance["label"] or LIVE_SOURCE
    points = [
        CarbonPoint(
            time=datetime.fromisoformat(ts),
            gco2_per_kwh=val,
            signal_type=SignalType.AVERAGE,
            quality=quality,
            is_forecast=is_fc,
            source=source,
        )
        for ts, val, is_fc, quality in points_key
    ]
    start = points[0].time
    end = start + SLOT_COUNT * SLOT
    signal = CarbonSignal(start=start, end=end, resolution_minutes=30, points=points, source=source)
    # CP-SAT uses integer intensity coefficients. Report emissions using the
    # original India readings, including any fractional component.
    accounting_intensities = [point.gco2_per_kwh for point in points] if provenance.get("zone") == INDIA_ZONE else None
    request = replay_request(signal, scenario, fairness, objective=objective)
    campus = scenario == "campus-microgrid"
    coordinator = CAMPUS_COORDINATOR if campus else COORDINATOR
    capacity_kw = request.shared_resource.capacity_kw
    baseline_kw = CAMPUS_BASELINE_KW if campus else BASELINE_KW
    horizon = SchedulingHorizon.create(signal.start, signal.end, signal.resolution_minutes)
    independent_request = request.model_copy(update={"coordination_mode": CoordinationMode.INDEPENDENT})
    independent = coordinator.coordinate(
        independent_request, signal, horizon=horizon, accounting_intensities=accounting_intensities,
    )
    coordinated, solved, merged = coordinator.coordinate_detailed(
        request, signal, horizon=horizon, accounting_intensities=accounting_intensities,
    )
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
        charging_cost_inr(asap_profile_kw, baseline_kw, rates_inr, 30)
        if asap_profile_kw
        else None
    )

    guaranteed_res = None
    solved_guaranteed = None
    merged_guaranteed = None
    if scenario == "shared-feeder" or (campus and guarantee):
        guaranteed_request = replay_request(signal, scenario, fairness, guarantee=True, objective=objective)
        guaranteed_res, solved_guaranteed, merged_guaranteed = coordinator.coordinate_detailed(
            guaranteed_request, signal, horizon=horizon, accounting_intensities=accounting_intensities,
        )
        if solved_guaranteed is not None:
            assert_per_bay_power_limit(merged_guaranteed, _allocations(solved_guaranteed))

    if campus:
        _verify_campus_dispatch(independent, independent=True)
        if coordinated.status in FEASIBLE:
            _verify_campus_dispatch(coordinated)
        if guaranteed_res is not None and guaranteed_res.status in FEASIBLE:
            _verify_campus_dispatch(guaranteed_res)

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
            "independent": charging_cost_inr(ind_profile_kw, baseline_kw, rates_inr, 30) if ind_profile_kw else None,
            "asap": asap_cost_inr,
            "coordinated": charging_cost_inr(coord_profile_kw, baseline_kw, rates_inr, 30) if coord_profile_kw else None,
            "guaranteed": charging_cost_inr(guar_profile_kw, baseline_kw, rates_inr, 30) if guar_profile_kw else None,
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
            accounting_intensities=accounting_intensities,
        )
        if scenario == "shared-feeder"
        else None
    )
    active = guaranteed_res if guarantee and guaranteed_res is not None else coordinated
    active_peak = active.metrics.peak_kw
    independent_peak = independent.metrics.peak_kw
    payload = {
        "capacity_kw": capacity_kw, "baseline_kw": baseline_kw, "slot_minutes": 30,
        "required_kwh": sum(
            job.energy_required_kwh if job.energy_required_kwh is not None else job.power_kw * job.duration_minutes / 60
            for job in request.jobs if job.job_type in (LoadType.DEFERRABLE_ATOMIC, LoadType.DEFERRABLE_INTERRUPTIBLE)
        ),
        "deadline": request.jobs[0].deadline_at,
        "active_plan": "guaranteed" if guarantee and guaranteed_res is not None else "coordinated",
        "objective": objective,
        "headroom_freed_kw": (
            round(independent_peak - active_peak, 2)
            if independent_peak is not None and active_peak is not None and active.status in FEASIBLE else None
        ),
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
    if scenario == "shared-feeder":
        frontier = compute_readiness_frontier(merged, rates_inr, accounting_intensities)
        if frontier is not None:
            payload["readiness_frontier"] = frontier
    if campus:
        payload["thermal_comfort_band_c"] = [CAMPUS_THERMAL_MIN_C, CAMPUS_THERMAL_MAX_C]
    if guarantee and guaranteed_res is not None and merged_guaranteed is not None:
        return payload, guaranteed_request, merged_guaranteed, solved_guaranteed
    return payload, request, merged, solved


def run_replay(
    scenario: ReplayCase,
    fairness: FairnessMode,
    disruption: bool = False,
    guarantee: bool = False,
    source: GridSource = "live",
    objective: ReplayObjective = "carbon",
) -> dict:
    signal, provenance = replay_signal(source=source)
    points_key = tuple(
        (p.time.isoformat(), p.gco2_per_kwh if source == "india" else round(p.gco2_per_kwh), p.is_forecast, p.quality)
        for p in signal.points
    )
    provenance_items = tuple(sorted(provenance.items()))
    payload, request, merged, solved = _solve_replay(
        scenario, fairness, guarantee, objective, points_key, provenance_items
    )
    recovery = _recover(request, merged, solved) if disruption and scenario != "campus-microgrid" and solved is not None else None
    return {**payload, "recovery": recovery}
