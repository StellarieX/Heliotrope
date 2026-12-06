from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import IncompleteRead
import json
from urllib.error import URLError

from fastapi.testclient import TestClient
import httpx
import pytest

from app.domain.carbon import Quality
from app.domain.coordination import FairnessMode
from app.domain.scheduling import ScheduleStatus
from app.main import app
from app.services import feeder_readiness, feeder_replay, feeder_snapshot

# Recorded NESO Great Britain half-hourly payloads (2026-12-01).
RECORDED_NESO_DEC1_00Z = [
    {"from": "2026-12-01T00:00Z", "to": "2026-12-01T00:30Z", "intensity": {"forecast": 69, "actual": 75, "index": "low"}},
    {"from": "2026-12-01T00:30Z", "to": "2026-12-01T01:00Z", "intensity": {"forecast": 71, "actual": 76, "index": "low"}},
    {"from": "2026-12-01T01:00Z", "to": "2026-12-01T01:30Z", "intensity": {"forecast": 73, "actual": 75, "index": "low"}},
    {"from": "2026-12-01T01:30Z", "to": "2026-12-01T02:00Z", "intensity": {"forecast": 73, "actual": 75, "index": "low"}},
    {"from": "2026-12-01T02:00Z", "to": "2026-12-01T02:30Z", "intensity": {"forecast": 71, "actual": 74, "index": "low"}},
    {"from": "2026-12-01T02:30Z", "to": "2026-12-01T03:00Z", "intensity": {"forecast": 68, "actual": 66, "index": "low"}},
    {"from": "2026-12-01T03:00Z", "to": "2026-12-01T03:30Z", "intensity": {"forecast": 64, "actual": 64, "index": "low"}},
    {"from": "2026-12-01T03:30Z", "to": "2026-12-01T04:00Z", "intensity": {"forecast": 63, "actual": 63, "index": "low"}},
    {"from": "2026-12-01T04:00Z", "to": "2026-12-01T04:30Z", "intensity": {"forecast": 63, "actual": 62, "index": "low"}},
    {"from": "2026-12-01T04:30Z", "to": "2026-12-01T05:00Z", "intensity": {"forecast": 67, "actual": 67, "index": "low"}},
    {"from": "2026-12-01T05:00Z", "to": "2026-12-01T05:30Z", "intensity": {"forecast": 71, "actual": 70, "index": "low"}},
    {"from": "2026-12-01T05:30Z", "to": "2026-12-01T06:00Z", "intensity": {"forecast": 80, "actual": 83, "index": "low"}},
]

# Recorded NESO /fw24h mixed actual + forecast response (2026-12-01T16:00Z).
RECORDED_NESO_DEC1_16Z_FW24H = [
    {"from": "2026-12-01T15:30Z", "to": "2026-12-01T16:00Z", "intensity": {"forecast": 131, "actual": 129, "index": "moderate"}},
    {"from": "2026-12-01T16:00Z", "to": "2026-12-01T16:30Z", "intensity": {"forecast": 128, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T16:30Z", "to": "2026-12-01T17:00Z", "intensity": {"forecast": 129, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T17:00Z", "to": "2026-12-01T17:30Z", "intensity": {"forecast": 132, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T17:30Z", "to": "2026-12-01T18:00Z", "intensity": {"forecast": 135, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T18:00Z", "to": "2026-12-01T18:30Z", "intensity": {"forecast": 135, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T18:30Z", "to": "2026-12-01T19:00Z", "intensity": {"forecast": 138, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T19:00Z", "to": "2026-12-01T19:30Z", "intensity": {"forecast": 139, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T19:30Z", "to": "2026-12-01T20:00Z", "intensity": {"forecast": 140, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T20:00Z", "to": "2026-12-01T20:30Z", "intensity": {"forecast": 136, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T20:30Z", "to": "2026-12-01T21:00Z", "intensity": {"forecast": 132, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T21:00Z", "to": "2026-12-01T21:30Z", "intensity": {"forecast": 127, "actual": None, "index": "moderate"}},
    {"from": "2026-12-01T21:30Z", "to": "2026-12-01T22:00Z", "intensity": {"forecast": 121, "actual": None, "index": "moderate"}},
]

DEC1_00Z_START = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
DEC1_16Z_START = datetime(2026, 12, 1, 16, 0, tzinfo=timezone.utc)


def _mock_live(monkeypatch, rows, start=DEC1_00Z_START):
    monkeypatch.setattr(feeder_replay, "_current_slot_start", lambda now=None: start)
    monkeypatch.setattr(feeder_replay, "_fetch_neso_rows", lambda url: rows)
    feeder_replay.clear_replay_cache()


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(feeder_replay, "LIVE_CSV", tmp_path / "feeder-grid-live.csv")
    monkeypatch.setattr(feeder_replay, "AUDITED_CSV", tmp_path / "feeder-grid.csv")
    monkeypatch.setattr(feeder_replay, "INDIA_CSV", tmp_path / "feeder-grid-in-we.csv")
    _mock_live(monkeypatch, RECORDED_NESO_DEC1_00Z, DEC1_00Z_START)
    yield TestClient(app)
    feeder_replay.clear_replay_cache()


def _india_history(start, granularity, values):
    step = timedelta(minutes=feeder_replay.INDIA_GRANULARITY_MINUTES[granularity])
    return {
        "zone": "IN-WE",
        "temporalGranularity": granularity,
        "history": [
            {
                "zone": "IN-WE",
                "datetime": (start + i * step).isoformat(),
                "carbonIntensity": value,
                "isEstimated": i == 1,
            }
            for i, value in enumerate(values)
        ],
    }


def _publish_india_fixture(monkeypatch):
    history = _india_history(
        DEC1_00Z_START, "hourly", [850.1234, 800.25, 750, 700.1, 650.5, 600.375, 550, 500],
    )
    monkeypatch.setenv("ELECTRICITY_MAPS_API_KEY", "test-token")

    def history_get(url, *, headers, timeout):
        assert url == "https://api.electricitymaps.com/v3/carbon-intensity/history?zone=IN-WE"
        assert headers == {"auth-token": "test-token"}
        assert timeout == 15
        return httpx.Response(200, json=history, request=httpx.Request("GET", url))

    monkeypatch.setattr(feeder_replay.httpx, "get", history_get)
    return feeder_replay.fetch_india_snapshot(feeder_replay.INDIA_CSV)


def test_india_requires_a_verified_snapshot(client, monkeypatch):
    url = "/api/v1/coordination/replay?source=india"
    response = client.get(url)
    assert response.status_code == 503
    unavailable = response.json()
    assert unavailable["code"] == "provider_unavailable"
    assert "ELECTRICITY_MAPS_API_KEY" not in response.text
    assert "fetch_feeder_grid.py" not in response.text
    _publish_india_fixture(monkeypatch)
    response = client.get(url)
    assert response.status_code == 200
    path = feeder_replay.INDIA_CSV
    assert response.json()["carbon"]["zone"] == "IN-WE"
    assert response.json()["carbon"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    path.write_bytes(path.read_bytes() + b"\n")
    tampered = client.get(url)
    assert tampered.status_code == 503
    assert tampered.json() == unavailable
    assert client.get("/api/v1/coordination/replay?source=live").status_code == 200


@pytest.mark.parametrize("problem", ["missing-slot", "wrong-zone", "bad-estimate"])
def test_india_requires_exact_slot_coverage_and_metadata(client, monkeypatch, problem):
    _publish_india_fixture(monkeypatch)
    path = feeder_replay.INDIA_CSV
    sidecar = feeder_replay.live_meta_path(path)
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    if problem == "missing-slot":
        rows = path.read_bytes().splitlines(keepends=True)
        path.write_bytes(b"".join(rows[:-1]))
        meta["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    elif problem == "wrong-zone":
        meta["zone"] = "IN-NO"
    else:
        meta["any_estimated"] = False
    sidecar.write_text(json.dumps(meta), encoding="utf-8")
    assert client.get("/api/v1/coordination/replay?source=india").status_code == 503


def test_india_verified_hourly_data_and_guarantee_accounting(client, monkeypatch):
    signal, provenance = _publish_india_fixture(monkeypatch)
    assert signal.points[2].quality is Quality.ESTIMATED
    assert signal.points[3].quality is Quality.ESTIMATED
    assert not any(point.is_forecast for point in signal.points)
    response = client.get("/api/v1/coordination/replay?source=india&guarantee=true")
    assert response.status_code == 200
    data = response.json()
    carbon = data["carbon"]
    assert carbon == provenance
    assert carbon["type"] == "AUDITED"
    assert carbon["label"] == "Electricity Maps, India Western Grid (IN-WE)"
    assert carbon["zone"] == "IN-WE"
    assert carbon["url"] == "https://app.electricitymaps.com/zone/IN-WE"
    assert carbon["date"] == "2026-12-01"
    assert carbon["window_start"] == DEC1_00Z_START.isoformat()
    assert carbon["window_end"] == (DEC1_00Z_START + timedelta(hours=6)).isoformat()
    assert carbon["temporal_granularity"] == "hourly"
    assert carbon["any_estimated"] is True
    assert carbon["sha256"] == hashlib.sha256(feeder_replay.INDIA_CSV.read_bytes()).hexdigest()
    assert data["active_plan"] == "guaranteed"
    assert data["tariff"]["label"] == "MPERC FY 2026-27 HT ToD reference"
    assert [slot["gco2_per_kwh"] for slot in data["slots"]] == [
        850.1234, 850.1234, 800.25, 800.25, 750, 750, 700.1, 700.1, 650.5, 650.5, 600.375, 600.375,
    ]
    assert [slot["tariff_inr_per_kwh"] for slot in data["slots"]] == [7.0] + [8.4] * 6 + [5.6] * 5
    assert client.get("/api/v1/coordination/replay").json()["carbon"]["type"] == "LIVE"
    assert client.get("/api/v1/coordination/replay?source=india&guarantee=true").json() == data

    plans = {plan["id"]: plan for plan in data["early_departure"]["plans"]}
    guarantee = plans["guaranteed"]
    assert guarantee["stranded_bays_at_checkpoint"] == 0
    assert guarantee["min_kwh_at_checkpoint"] == 4
    assert plans["coordinated"]["stranded_bays_at_checkpoint"] == 6
    for trajectory in guarantee["charged_kwh_by_bay"].values():
        assert trajectory[-1] == 8
        assert all(0 <= 2 * (after - before) <= 8 for before, after in zip(trajectory, trajectory[1:]))
    assert max(guarantee["profile_kw"]) <= 20

    comparison = data["comparison"]
    for strategy in ("independent", "asap", "coordinated", "guaranteed"):
        result = comparison[strategy]
        if strategy == "asap":
            profile, co2 = result["profile_kw"], result["co2_kg"]
        else:
            profile = [point["total_kw"] for point in result["aggregate_profile"]]
            co2 = result["metrics"]["total_co2_kg"]
        charging = [(power - data["baseline_kw"]) * 0.5 for power in profile]
        assert sum(charging) == data["required_kwh"]
        expected_co2 = sum(kwh * slot["gco2_per_kwh"] / 1000 for kwh, slot in zip(charging, data["slots"]))
        expected_inr = sum(kwh * slot["tariff_inr_per_kwh"] for kwh, slot in zip(charging, data["slots"]))
        assert co2 == pytest.approx(expected_co2)
        assert comparison["costs_inr"][strategy] == pytest.approx(expected_inr)
        if strategy in plans:
            assert plans[strategy]["co2_kg"] == pytest.approx(expected_co2)
            assert plans[strategy]["cost_inr"] == pytest.approx(expected_inr)
    assert data["early_departure"]["carbon_cost_of_readiness_kg"] == pytest.approx(
        guarantee["co2_kg"] - data["early_departure"]["pausable_reference_co2_kg"]
    )


@pytest.mark.parametrize(("granularity", "step"), [("30_minutes", 1), ("15_minutes", 2)])
def test_india_fetch_prefers_local_morning_and_samples_half_hours(granularity, step):
    history = _india_history(DEC1_00Z_START, granularity, range(40 * step))
    start, resolved, readings = feeder_replay._india_window(history)
    assert start == DEC1_00Z_START + timedelta(minutes=30)
    assert resolved == granularity
    assert [value for value, _ in readings] == list(range(step, 13 * step, step))
    assert any(estimated for _, estimated in readings) == (step == 1)


def test_india_fetch_falls_back_to_a_complete_window_without_filling_gaps():
    history = _india_history(
        DEC1_00Z_START, "hourly",
        [650, 640, float("nan"), 620, 610, 600, 590, 580, 570],
    )
    start, _, readings = feeder_replay._india_window(history)
    assert start == DEC1_00Z_START + timedelta(hours=3)
    assert [value for value, _ in readings[::2]] == [620, 610, 600, 590, 580, 570]
    history["history"].pop()
    with pytest.raises(ValueError, match="contiguous six-hour window"):
        feeder_replay._india_window(history)


def test_india_fetch_requires_key_without_attempting_request(monkeypatch, tmp_path):
    monkeypatch.delenv("ELECTRICITY_MAPS_API_KEY", raising=False)
    monkeypatch.setattr(feeder_replay.httpx, "get", lambda *args, **kwargs: pytest.fail("unexpected request"))
    path = tmp_path / "feeder-grid-in-we.csv"
    with pytest.raises(feeder_replay.ProviderNotAvailable, match="Set ELECTRICITY_MAPS_API_KEY"):
        feeder_replay.fetch_india_snapshot(path)
    assert not path.exists()


def test_live_fetch_persists_verified_csv_and_accounts_for_energy_and_inr(client):
    assert not hasattr(feeder_replay, "SYNTHETIC_INTENSITY")

    data = client.get("/api/v1/coordination/replay").json()
    comparison = data["comparison"]
    independent = comparison["independent"]["metrics"]
    coordinated = comparison["coordinated"]["metrics"]
    guaranteed = comparison["guaranteed"]["metrics"]

    assert data["carbon"]["type"] == "LIVE"
    assert data["carbon"]["label"] == feeder_replay.LIVE_SOURCE
    assert data["carbon"]["url"] == feeder_replay.live_neso_url(DEC1_00Z_START)
    assert data["carbon"]["fetched_at"] is not None
    assert data["carbon"]["window_start"] == DEC1_00Z_START.isoformat()

    # Live fetch persisted CSV and matching SHA-256 sidecar.
    assert feeder_replay.LIVE_CSV.is_file()
    meta_path = feeder_replay.live_meta_path(feeder_replay.LIVE_CSV)
    assert meta_path.is_file()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["sha256"] == hashlib.sha256(feeder_replay.LIVE_CSV.read_bytes()).hexdigest()

    assert data["tariff"]["label"] == feeder_replay.MPERC_TARIFF_LABEL
    assert data["tariff"]["currency"] == "INR"
    assert independent["peak_kw"] == 50
    assert independent["capacity_violations"] == 2
    assert coordinated["peak_kw"] == 18
    assert coordinated["capacity_violations"] == 0
    assert guaranteed["peak_kw"] == 18
    assert guaranteed["capacity_violations"] == 0
    assert (
        independent["total_energy_kwh"]
        == coordinated["total_energy_kwh"]
        == guaranteed["total_energy_kwh"]
        == data["required_kwh"]
    )
    assert data["recovery"] is None

    contributions = [
        (kw - data["baseline_kw"]) * slot["gco2_per_kwh"] * data["slot_minutes"] / 60_000
        for kw, slot in zip(comparison["asap"]["profile_kw"], data["slots"], strict=True)
    ]
    assert comparison["asap"]["co2_kg"] == pytest.approx(sum(contributions))
    assert coordinated["total_co2_kg"] < comparison["asap"]["co2_kg"]
    assert guaranteed["total_co2_kg"] < comparison["asap"]["co2_kg"]

    asap_inr = sum(
        (kw - data["baseline_kw"]) * slot["tariff_inr_per_kwh"] * data["slot_minutes"] / 60
        for kw, slot in zip(comparison["asap"]["profile_kw"], data["slots"], strict=True)
    )
    assert comparison["asap"]["cost_inr"] == pytest.approx(asap_inr)
    assert comparison["costs_inr"]["asap"] == pytest.approx(asap_inr)
    assert comparison["costs_inr"]["guaranteed"] < comparison["costs_inr"]["asap"]
    assert comparison["costs_inr"]["coordinated"] < comparison["costs_inr"]["asap"]


def test_live_fw24h_prefers_actual_else_forecast_and_handles_evening_curve(client, monkeypatch):
    _mock_live(monkeypatch, RECORDED_NESO_DEC1_16Z_FW24H, DEC1_16Z_START)
    resp = client.get("/api/v1/coordination/replay?guarantee=true&disruption=true")
    assert resp.status_code == 200
    data = resp.json()
    assert data["carbon"]["type"] == "LIVE"
    assert data["slots"][0]["timestamp"] == DEC1_16Z_START.isoformat()
    assert data["slots"][0]["gco2_per_kwh"] == 128
    assert data["slots"][-1]["gco2_per_kwh"] == 121
    assert data["comparison"]["guaranteed"]["metrics"]["peak_kw"] == 18
    assert data["recovery"]["status"] == "OPTIMAL"
    assert max(data["recovery"]["profile_kw"]) <= data["capacity_kw"]


def test_minimax_and_missed_start_keep_shared_limit(client):
    average = client.get("/api/v1/coordination/replay?fairness=AVG").json()
    minimax = client.get("/api/v1/coordination/replay?fairness=MAX&disruption=true").json()
    minimax_worst = minimax["comparison"]["coordinated"]["metrics"]["worst_inconvenience"]
    average_worst = average["comparison"]["coordinated"]["metrics"]["worst_inconvenience"]
    assert minimax_worst <= average_worst
    assert minimax_worst == 5000.0
    recovery = minimax["recovery"]
    assert recovery["version"] == 2
    assert max(recovery["profile_kw"]) <= minimax["capacity_kw"]
    charged = sum(kw - minimax["baseline_kw"] for kw in recovery["profile_kw"]) * minimax["slot_minutes"] / 60
    assert charged == minimax["required_kwh"]
    moved = {change["job_id"]: change for change in recovery["changes"]}
    assert recovery["job_id"] in moved
    assert moved[recovery["job_id"]]["new_start"] >= recovery["timestamp"]
    assert recovery["committed_jobs"]
    assert set(recovery["committed_jobs"]).isdisjoint(moved)


def test_infeasible_deadline_has_a_verified_retest(client):
    data = client.get("/api/v1/coordination/replay?scenario=short-deadline&disruption=true").json()
    assert data["comparison"]["coordinated"]["status"] == "INFEASIBLE"
    assert not data["comparison"]["coordinated"]["aggregate_profile"]
    assert data["comparison"]["guaranteed"] is None
    assert data["comparison"]["solver"] is None
    assert data["recovery"] is None
    assert data["early_departure"] is None
    assert data["diagnostic"]["available_kwh"] < data["required_kwh"]
    assert data["diagnostic"]["retest_status"] in {"FEASIBLE", "OPTIMAL"}


def test_every_bay_can_leave_at_hour_two_with_four_kwh(client):
    response = client.get("/api/v1/coordination/replay")
    assert response.status_code == 200
    replay = response.json()
    departure = replay["early_departure"]
    checkpoint = departure["checkpoint_minutes"] // replay["slot_minutes"]
    assert checkpoint == 4
    assert departure["minimum_kwh"] == 4
    assert len(departure["bays"]) == 6

    plans = {plan["id"]: plan for plan in departure["plans"]}
    for plan in plans.values():
        assert set(plan["charged_kwh_by_bay"]) == set(departure["bays"])
        for trajectory in plan["charged_kwh_by_bay"].values():
            assert len(trajectory) == len(replay["slots"]) + 1
            assert trajectory[0] == 0
            assert trajectory[-1] == 8
            increments = [right - left for left, right in zip(trajectory, trajectory[1:])]
            assert all(increment in {0, 4} for increment in increments)
            assert all(2 * increment <= 8 for increment in increments)

    asap = plans["asap"]
    assert asap["at_checkpoint_kwh_by_bay"]["bay-5"] == 0
    assert asap["at_checkpoint_kwh_by_bay"]["bay-6"] == 0
    assert asap["stranded_bays_at_checkpoint"] == 2

    coordinated = plans["coordinated"]
    assert all(value == 0 for value in coordinated["at_checkpoint_kwh_by_bay"].values())
    assert coordinated["stranded_bays_at_checkpoint"] == 6

    guarantee = plans["guaranteed"]
    assert guarantee["status"] == "OPTIMAL"
    assert guarantee["min_kwh_at_checkpoint"] == 4
    assert guarantee["stranded_bays_at_checkpoint"] == 0
    trajectories = list(guarantee["charged_kwh_by_bay"].values())
    assert min(trajectory[checkpoint] for trajectory in trajectories) == 4
    for slot, demand in enumerate(guarantee["profile_kw"]):
        charging_kw = 2 * sum(trajectory[slot + 1] - trajectory[slot] for trajectory in trajectories)
        assert demand == replay["baseline_kw"] + charging_kw <= replay["capacity_kw"]
    assert departure["guarantee_extra_co2_kg"] == pytest.approx(
        guarantee["co2_kg"] - departure["pausable_reference_co2_kg"]
    )
    assert departure["carbon_cost_of_readiness_kg"] == pytest.approx(departure["guarantee_extra_co2_kg"])
    assert departure["guarantee_extra_co2_kg"] > 0
    assert departure["co2_saved_vs_asap_kg"] == pytest.approx(asap["co2_kg"] - guarantee["co2_kg"])
    assert departure["co2_saved_vs_asap_kg"] > 0
    assert departure["cost_saved_vs_asap_inr"] == pytest.approx(asap["cost_inr"] - guarantee["cost_inr"])
    assert departure["cost_saved_vs_asap_inr"] > 0


def test_per_bay_non_overlap_and_eight_kw_guard(client):
    from app.domain.horizon import SchedulingHorizon

    signal, _ = feeder_replay.replay_signal()
    horizon = SchedulingHorizon.create(signal.start, signal.end, signal.resolution_minutes)
    request = feeder_replay.replay_request(signal, "shared-feeder", FairnessMode.MAX, guarantee=True)
    by_bay: dict[str, dict[str, object]] = {}
    for job in request.jobs:
        stage = job.id.rsplit("-", 1)[-1]
        by_bay.setdefault(job.participant_id or "", {})[stage] = job
    assert len(by_bay) == 6
    for bay_id, stages in by_bay.items():
        assert stages["floor"].deadline_at == signal.start + timedelta(hours=2)
        assert stages["flex"].release_at == signal.start + timedelta(hours=2)
        assert stages["flex"].release_at >= stages["floor"].deadline_at, bay_id

    _, _, merged = feeder_replay.COORDINATOR.coordinate_detailed(request, signal, horizon=horizon)
    with pytest.raises(RuntimeError, match="single-bay limit"):
        feeder_readiness.assert_per_bay_power_limit(
            merged,
            {"bay-1-floor": {2: 8000}, "bay-1-flex": {2: 8000}},
        )


def test_atomic_contiguity_guard_and_guaranteed_missed_start_recovery(client, monkeypatch):
    from app.domain.horizon import SchedulingHorizon

    signal, _ = feeder_replay.replay_signal()
    horizon = SchedulingHorizon.create(signal.start, signal.end, signal.resolution_minutes)
    standard_req = feeder_replay.replay_request(signal, "shared-feeder", FairnessMode.MAX, guarantee=False)
    _, _, standard_merged = feeder_replay.COORDINATOR.coordinate_detailed(standard_req, signal, horizon=horizon)
    with pytest.raises(RuntimeError, match="contiguity"):
        feeder_replay._assert_atomic_contiguity(standard_merged, {"bay-1": {1: 8000, 3: 8000}})

    # Guaranteed recovery succeeds when floor starts at slot 0 (NESO Dec 1 00Z).
    resp = client.get("/api/v1/coordination/replay?guarantee=true&disruption=true")
    assert resp.status_code == 200
    data = resp.json()
    assert data["active_plan"] == "guaranteed"
    recovery = data["recovery"]
    assert recovery["status"] == "OPTIMAL"
    assert recovery["version"] == 2
    assert max(recovery["profile_kw"]) <= data["capacity_kw"]
    charged = sum(kw - data["baseline_kw"] for kw in recovery["profile_kw"]) * data["slot_minutes"] / 60
    assert charged == data["required_kwh"]

    # Falling initial curve starts floor at slot 1, so missing slot 1 leaves 4 bay-slots for 5 floors -> INFEASIBLE.
    falling_rows = [
        {
            "from": (DEC1_00Z_START + i * feeder_replay.SLOT).strftime("%Y-%m-%dT%H:%MZ"),
            "intensity": {"forecast": v, "actual": None},
        }
        for i, v in enumerate((250, 210, 180, 150, 130, 110, 100, 105, 115, 135, 160, 190))
    ]
    _mock_live(monkeypatch, falling_rows, DEC1_00Z_START)
    infeasible_resp = client.get("/api/v1/coordination/replay?guarantee=true&disruption=true")
    assert infeasible_resp.status_code == 200
    assert infeasible_resp.json()["recovery"]["status"] == "INFEASIBLE"


def test_network_failure_falls_back_to_verified_cached_snapshot_else_503(client, monkeypatch):
    # 1. Populate verified live snapshot via successful live call.
    first = client.get("/api/v1/coordination/replay")
    assert first.status_code == 200
    assert first.json()["carbon"]["type"] == "LIVE"

    # 2. Simulate NESO outage: must serve last SHA-256-verified snapshot as CACHED.
    def fail_fetch(_url: str):
        raise URLError("network unreachable")

    monkeypatch.setattr(feeder_replay, "_fetch_neso_rows", fail_fetch)
    feeder_replay.clear_replay_cache()
    cached_resp = client.get("/api/v1/coordination/replay")
    assert cached_resp.status_code == 200
    cached_carbon = cached_resp.json()["carbon"]
    assert cached_carbon["type"] == "CACHED"
    assert cached_carbon["label"] == feeder_replay.CACHED_SOURCE
    assert cached_carbon["fetched_at"] == first.json()["carbon"]["fetched_at"]

    # 3. Tamper with sidecar SHA-256: refuses unverified snapshot and returns HTTP 503.
    meta_path = feeder_replay.live_meta_path(feeder_replay.LIVE_CSV)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["sha256"] = "0" * 64
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    feeder_replay.clear_replay_cache()
    tampered_resp = client.get("/api/v1/coordination/replay")
    assert tampered_resp.status_code == 503
    assert tampered_resp.json()["code"] == "provider_unavailable"

    # 4. Restore the sidecar and remove only the CSV. A digest alone is insufficient.
    meta["sha256"] = hashlib.sha256(feeder_replay.LIVE_CSV.read_bytes()).hexdigest()
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    feeder_replay.LIVE_CSV.unlink()
    feeder_replay.clear_replay_cache()
    offline_resp = client.get("/api/v1/coordination/replay")
    assert offline_resp.status_code == 503
    assert offline_resp.json()["code"] == "provider_unavailable"


def test_audited_source_requires_verified_sha256_else_503(client, monkeypatch):
    # 1. Missing audited CSV returns HTTP 503 even when live mock is healthy.
    missing = client.get("/api/v1/coordination/replay?source=audited")
    assert missing.status_code == 503
    assert missing.json()["code"] == "provider_unavailable"

    # 2. Fetch audited snapshot with SHA-256 sidecar -> returns AUDITED Dec 1 benchmarks.
    monkeypatch.setattr(feeder_replay, "_fetch_neso_rows", lambda _url: RECORDED_NESO_DEC1_00Z)
    feeder_replay.fetch_audited_snapshot(feeder_replay.AUDITED_CSV)
    feeder_replay.clear_replay_cache()

    ok = client.get("/api/v1/coordination/replay?source=audited&guarantee=true")
    assert ok.status_code == 200
    payload = ok.json()
    assert payload["carbon"]["type"] == "AUDITED"
    assert payload["carbon"]["label"] == feeder_replay.AUDITED_SOURCE
    assert payload["carbon"]["window_start"] == DEC1_00Z_START.isoformat()
    assert payload["early_departure"]["co2_saved_vs_asap_kg"] == pytest.approx(0.216)
    assert payload["early_departure"]["cost_saved_vs_asap_inr"] == pytest.approx(44.80)

    # 3. Tampering with SHA-256 sidecar returns HTTP 503, never synthetic.
    audited_meta_path = feeder_replay.live_meta_path(feeder_replay.AUDITED_CSV)
    meta = json.loads(audited_meta_path.read_text(encoding="utf-8"))
    meta["sha256"] = "0" * 64
    audited_meta_path.write_text(json.dumps(meta), encoding="utf-8")
    feeder_replay.clear_replay_cache()

    tampered = client.get("/api/v1/coordination/replay?source=audited")
    assert tampered.status_code == 503
    assert tampered.json()["code"] == "provider_unavailable"


def test_truncated_upstream_preserves_mixed_point_classification(client, monkeypatch):
    rows = [dict(row) for row in RECORDED_NESO_DEC1_16Z_FW24H]
    rows[1]["intensity"] = {"actual": 121, "forecast": 128}
    _mock_live(monkeypatch, rows, DEC1_16Z_START)
    live, provenance = feeder_replay.replay_signal()
    assert live.points[0].quality == Quality.MEASURED
    assert live.points[1].quality == Quality.ESTIMATED

    def truncated(_url):
        raise IncompleteRead(b'{"data": [', 24)

    monkeypatch.setattr(feeder_replay, "_fetch_neso_rows", truncated)
    feeder_replay.clear_replay_cache()
    cached, cached_provenance = feeder_replay.replay_signal()
    assert cached_provenance["type"] == "CACHED"
    assert cached_provenance["fetched_at"] == provenance["fetched_at"]
    assert [(p.gco2_per_kwh, p.is_forecast, p.quality) for p in cached.points] == [
        (p.gco2_per_kwh, p.is_forecast, p.quality) for p in live.points
    ]
    feeder_replay.LIVE_CSV.write_bytes(feeder_replay.LIVE_CSV.read_bytes() + b"\n")
    assert client.get("/api/v1/coordination/replay").status_code == 503


@pytest.mark.parametrize("bad_metadata", [b"\xff", b"[]", b'{"start": null}', b'{"start": "9999-12-31T23:30:00Z"}', b'{"fetched_at": "bad"}'])
def test_invalid_snapshot_metadata_is_unavailable(client, monkeypatch, bad_metadata):
    feeder_replay.replay_signal()
    meta_path = feeder_replay.live_meta_path(feeder_replay.LIVE_CSV)
    if bad_metadata.startswith(b"{"):
        original = json.loads(meta_path.read_bytes())
        bad_metadata = json.dumps({**original, **json.loads(bad_metadata)}).encode()
    meta_path.write_bytes(bad_metadata)

    def unavailable(_url):
        raise URLError("offline")

    monkeypatch.setattr(feeder_replay, "_fetch_neso_rows", unavailable)
    feeder_replay.clear_replay_cache()
    response = client.get("/api/v1/coordination/replay")
    assert response.status_code == 503
    assert response.json()["code"] == "provider_unavailable"


def test_audited_fetch_refuses_forecasts_and_preserves_existing_snapshot(client, monkeypatch):
    path = feeder_replay.AUDITED_CSV
    feeder_replay.fetch_audited_snapshot(path)
    original = path.read_bytes()
    rows = [dict(row) for row in RECORDED_NESO_DEC1_00Z]
    rows[0]["intensity"] = {"actual": None, "forecast": 69}
    monkeypatch.setattr(feeder_replay, "_fetch_neso_rows", lambda _url: rows)
    with pytest.raises(ValueError, match="missing actual intensity for slot"):
        feeder_replay.fetch_audited_snapshot(path)
    assert path.read_bytes() == original
    assert client.get("/api/v1/coordination/replay?source=audited").status_code == 200


def test_legacy_live_snapshot_has_unknown_forecast_status(client, monkeypatch):
    original, original_provenance = feeder_replay.replay_signal()
    for path in (feeder_replay.LIVE_CSV, feeder_replay.AUDITED_CSV):
        data = "timestamp,carbon_intensity_gco2_per_kwh\n" + "".join(
            f"{p.time.isoformat()},{p.gco2_per_kwh}\n" for p in original.points
        )
        path.write_text(data, encoding="utf-8")
        feeder_replay.live_meta_path(path).write_text(json.dumps({
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "start": original_provenance["window_start"],
            "fetched_at": original_provenance["fetched_at"],
        }), encoding="utf-8")

    def unavailable(_url):
        raise URLError("offline")

    monkeypatch.setattr(feeder_replay, "_fetch_neso_rows", unavailable)
    feeder_replay.clear_replay_cache()
    cached, provenance = feeder_replay.replay_signal()
    assert provenance["forecast_status"] == "unknown"
    assert provenance["fetched_at"] == original_provenance["fetched_at"]
    assert [p.gco2_per_kwh for p in cached.points] == [p.gco2_per_kwh for p in original.points]
    assert all(p.quality == Quality.ESTIMATED and p.is_forecast for p in cached.points)
    assert client.get("/api/v1/coordination/replay?source=audited").status_code == 503


def test_interrupted_publication_restores_previous_point_bytes(client, monkeypatch):
    _, previous = feeder_replay.replay_signal()
    path = feeder_replay.LIVE_CSV
    previous_csv = path.read_bytes()
    _mock_live(monkeypatch, RECORDED_NESO_DEC1_16Z_FW24H, DEC1_16Z_START)
    real_write = feeder_snapshot._atomic_write

    def interrupt_before_sidecar(path_to_write, data):
        if path_to_write == feeder_snapshot.live_meta_path(path):
            raise OSError("simulated interruption")
        real_write(path_to_write, data)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(feeder_snapshot, "_atomic_write", interrupt_before_sidecar)
        with pytest.raises(OSError, match="simulated interruption"):
            feeder_replay.replay_signal(refresh=True)

    new_csv = path.read_bytes()
    assert new_csv != previous_csv
    cached, cached_provenance = feeder_replay._load_verified_cached_snapshot(path)
    assert cached.start == DEC1_00Z_START
    assert cached_provenance["fetched_at"] == previous["fetched_at"]

    path.write_bytes(new_csv + b"\n")
    assert feeder_replay._load_verified_cached_snapshot(path) is None
    path.unlink()
    assert feeder_replay._load_verified_cached_snapshot(path) is None
    path.write_bytes(new_csv)
    fresh, _ = feeder_replay.replay_signal(refresh=True)
    assert fresh.start == DEC1_16Z_START
    assert feeder_replay._load_verified_cached_snapshot(path)[0].start == fresh.start
    assert not feeder_snapshot._journal_path(path).exists()


def test_verified_csv_is_parsed_from_the_hashed_bytes(client, monkeypatch):
    live, _ = feeder_replay.replay_signal()
    read_snapshot = feeder_replay.read_snapshot

    def replace_after_verification(path):
        verified = read_snapshot(path)
        path.write_bytes(b"unverified replacement bytes")
        return verified

    monkeypatch.setattr(feeder_replay, "read_snapshot", replace_after_verification)
    cached, _ = feeder_replay._load_verified_cached_snapshot(feeder_replay.LIVE_CSV)
    assert [p.gco2_per_kwh for p in cached.points] == [p.gco2_per_kwh for p in live.points]


def test_concurrent_publications_keep_newest_window_and_matching_digest(client):
    path = feeder_replay.LIVE_CSV
    fetched_at = datetime.now(timezone.utc).isoformat()

    def publish(rows, start):
        points = feeder_replay._parse_neso_rows(rows, start)
        return feeder_replay._persist_snapshot(path, points, {
            "start": start.isoformat(),
            "url": feeder_replay.live_neso_url(start),
            "fetched_at": fetched_at,
        })

    with ThreadPoolExecutor(max_workers=2) as workers:
        newest = workers.submit(publish, RECORDED_NESO_DEC1_16Z_FW24H, DEC1_16Z_START)
        older = workers.submit(publish, RECORDED_NESO_DEC1_00Z, DEC1_00Z_START)
        assert newest.result()
        older.result()

    cached, _ = feeder_replay._load_verified_cached_snapshot(path)
    assert cached.start == DEC1_16Z_START
    assert cached.points[0].gco2_per_kwh == 128
    assert cached.points[0].is_forecast


def test_readiness_frontier_proves_discrete_packing_cliff(client):
    feeder_replay.fetch_audited_snapshot(feeder_replay.AUDITED_CSV)
    response = client.get("/api/v1/coordination/replay?source=audited")
    assert response.status_code == 200
    replay = response.json()
    frontier = replay["readiness_frontier"]
    assert frontier["max_feasible_kwh"] == 4
    assert frontier["discrete_cliff_kwh"] == 6
    assert frontier["discrete_usable_kwh_hr2"] == 32
    assert frontier["continuous_headroom_kwh_hr2"] == 36
    assert replay["headroom_freed_kw"] == 32
    points = frontier["points"]
    assert [point["min_kwh_by_hr2"] for point in points] == [0, 2, 4, 6, 8]
    assert [point["status"] for point in points] == ["OPTIMAL"] * 3 + ["INFEASIBLE"] * 2
    assert [point["continuous_energy_fits"] for point in points] == [True] * 4 + [False]
    assert [point["stranded_bays_at_hr2"] for point in points] == [6, 6, 0, None, None]
    # Independent lower bound: allocate each floor's total early energy in the
    # cheapest early slots, then buy the rest at the globally cleanest slots.
    early, late = [sorted(
        slot["gco2_per_kwh"] for slot in window for _ in range(4)
    ) for window in (replay["slots"][:4], replay["slots"][4:])]
    for point in points[:3]:
        floor = point["min_kwh_by_hr2"]
        early_blocks = 6 * floor // 2
        expected_co2 = 2 * (sum(early[:early_blocks]) + sum(late[:24 - early_blocks])) / 1000
        assert point["co2_kg"] == pytest.approx(expected_co2)
        assert point["extra_co2_vs_zero_kg"] == pytest.approx(expected_co2 - points[0]["co2_kg"])
        expected_marginal = round((expected_co2 - points[0]["co2_kg"]) * 1000 / floor, 1) if floor else None
        assert point["marginal_gco2_per_kwh_floor"] == expected_marginal
    for point in points[3:]:
        for field in ("co2_kg", "cost_inr", "extra_co2_vs_zero_kg", "marginal_gco2_per_kwh_floor"):
            assert point[field] is None


def test_objective_cost_reduces_mperc_spend_with_valid_cp_sat_objective(client):
    results = {}
    for objective in ("carbon", "balanced", "cost"):
        response = client.get(f"/api/v1/coordination/replay?objective={objective}")
        assert response.status_code == 200
        replay = response.json()
        assert replay["objective"] == objective
        comparison = replay["comparison"]
        # CP-SAT rejects int64 overflow as MODEL_INVALID. Both models must
        # return proven optima at every weight, with the same hard constraints.
        for plan in ("coordinated", "guaranteed"):
            assert comparison[plan]["solver_status"] == comparison[plan]["status"] == "OPTIMAL"
            assert comparison[plan]["metrics"]["capacity_violations"] == 0
            assert comparison[plan]["metrics"]["total_energy_kwh"] == 48
        results[objective] = comparison
    pure_cost = {objective: result["costs_inr"]["coordinated"] for objective, result in results.items()}
    assert pure_cost["cost"] < pure_cost["carbon"]
    assert pure_cost["cost"] <= pure_cost["balanced"] <= pure_cost["carbon"]
    assert results["balanced"]["costs_inr"]["guaranteed"] < results["carbon"]["costs_inr"]["guaranteed"]
    guarantee_penalty = (
        results["balanced"]["guaranteed"]["metrics"]["total_co2_kg"]
        - results["carbon"]["guaranteed"]["metrics"]["total_co2_kg"]
    )
    assert 0 <= guarantee_penalty < 0.05
    assert client.get("/api/v1/coordination/replay?objective=unknown").status_code == 422


@pytest.mark.parametrize("guarantee", [False, True])
def test_campus_microgrid_joint_dispatch(client, guarantee):
    response = client.get(f"/api/v1/coordination/replay?scenario=campus-microgrid&guarantee={str(guarantee).lower()}")
    assert response.status_code == 200
    replay = response.json()
    assert replay["capacity_kw"] == 25
    assert replay["baseline_kw"] == 3
    assert replay["active_plan"] == ("guaranteed" if guarantee else "coordinated")
    assert "readiness_frontier" not in replay
    independent = replay["comparison"]["independent"]
    active = replay["comparison"][replay["active_plan"]]
    assert independent["metrics"]["peak_kw"] > 25 >= active["metrics"]["peak_kw"]
    assert active["status"] in ("OPTIMAL", "FEASIBLE")
    assert replay["headroom_freed_kw"] == pytest.approx(round(independent["metrics"]["peak_kw"] - active["metrics"]["peak_kw"], 2))
    for result in (independent, active):
        assert {job["load_type"] for job in result["jobs"]} == {"DEFERRABLE_INTERRUPTIBLE", "THERMAL", "DEFERRABLE_ATOMIC"}
        assert all(slot["baseline_kw"] == 3 for slot in result["aggregate_profile"])
        for job in result["jobs"]:
            if job["load_type"] == "THERMAL":
                temperatures = job["thermal_trajectory_c"]
                assert len(temperatures) == len(replay["slots"]) + 1
                assert 45 < min(temperatures) == job["thermal_min_c"]
                assert 60 > max(temperatures) == job["thermal_max_c"]
            if job["load_type"] == "DEFERRABLE_INTERRUPTIBLE":
                assert job["power_kw"] == 8
                stage = guarantee and result is active
                assert job["energy_kwh"] == (4 if stage else 8)
                if stage:
                    checkpoint = replay["slots"][4]["timestamp"]
                    if job["job_id"].endswith("-floor"):
                        assert job["scheduled_end"] <= checkpoint
                    else:
                        assert job["scheduled_start"] >= checkpoint


def test_readiness_frontier_accepts_feasible_without_500(client, monkeypatch):
    _publish_india_fixture(monkeypatch)
    feeder_replay.clear_replay_cache()
    real_schedule = feeder_readiness.PausableChargingScheduler.schedule

    def feasible_at_four(self, scheduler_input):
        result = real_schedule(self, scheduler_input)
        if self.minimum_kwh == 4 and result.status is ScheduleStatus.OPTIMAL:
            result = result.model_copy(update={"status": ScheduleStatus.FEASIBLE})
        return result

    monkeypatch.setattr(feeder_readiness.PausableChargingScheduler, "schedule", feasible_at_four)
    response = client.get("/api/v1/coordination/replay?source=india")
    assert response.status_code == 200
    frontier = response.json()["readiness_frontier"]
    assert frontier["max_feasible_kwh"] == 4
    assert frontier["discrete_cliff_kwh"] == 6
    assert [point["status"] for point in frontier["points"]] == [
        "OPTIMAL",
        "OPTIMAL",
        "FEASIBLE",
        "INFEASIBLE",
        "INFEASIBLE",
    ]

