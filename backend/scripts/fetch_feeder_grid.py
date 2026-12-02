"""Fetch and persist real NESO grid snapshots for the shared-feeder coordinator."""

import argparse
from typing import Literal

from app.services.feeder_replay import (
    AUDITED_CSV,
    LIVE_CSV,
    fetch_audited_snapshot,
    live_meta_path,
    replay_signal,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        choices=("live", "audited", "all"),
        default="all",
        help="Which verified NESO dataset to fetch and persist (default: all).",
    )
    args = parser.parse_args()
    target: Literal["live", "audited", "all"] = args.source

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
