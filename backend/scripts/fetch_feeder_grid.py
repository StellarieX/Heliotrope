"""Fetch and persist real grid snapshots for the shared-feeder coordinator."""

import argparse

from app.services.carbon_provider import ProviderNotAvailable
from app.services.feeder_replay import (
    AUDITED_CSV,
    INDIA_CSV,
    LIVE_CSV,
    fetch_audited_snapshot,
    fetch_india_snapshot,
    live_meta_path,
    replay_signal,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        choices=("live", "audited", "india", "all"),
        default="all",
        help="Which verified grid dataset to fetch and persist (default: all).",
    )
    target = parser.parse_args().source

    if target in ("india", "all"):
        try:
            signal, provenance = fetch_india_snapshot(INDIA_CSV)
        except (ProviderNotAvailable, OSError) as exc:
            parser.exit(1, f"{exc}\n")
        print(
            f"Verified {len(signal.points)} Electricity Maps IN-WE slots ({provenance['window_start']} to "
            f"{provenance['window_end']}) at {INDIA_CSV} (meta: {live_meta_path(INDIA_CSV)})"
        )
    if target in ("live", "all"):
        signal, provenance = replay_signal(source="live", refresh=True)
        action = "Saved" if provenance["type"] == "LIVE" else "Using cached"
        print(
            f"{action} {len(signal.points)} live NESO slots ({provenance['window_start']} to "
            f"{provenance['window_end']}) to {LIVE_CSV} (meta: {live_meta_path(LIVE_CSV)})"
        )
    if target in ("audited", "all"):
        signal, provenance = fetch_audited_snapshot(AUDITED_CSV)
        print(
            f"Saved {len(signal.points)} audited NESO slots ({provenance['window_start']} to "
            f"{provenance['window_end']}) to {AUDITED_CSV} (meta: {live_meta_path(AUDITED_CSV)})"
        )


if __name__ == "__main__":
    main()
