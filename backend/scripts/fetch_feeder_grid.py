"""Fetch and persist the live 6-hour NESO window for the shared-feeder coordinator."""

from app.services.feeder_replay import LIVE_CSV, clear_replay_cache, live_meta_path, replay_signal


def main() -> None:
    clear_replay_cache()
    signal, provenance = replay_signal()
    print(
        f"Saved {len(signal.points)} NESO slots ({provenance['window_start']} to "
        f"{provenance['window_end']}) to {LIVE_CSV} (meta: {live_meta_path(LIVE_CSV)})"
    )


if __name__ == "__main__":
    main()
