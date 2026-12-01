"""Save the fixed public grid window used by the shared-feeder replay."""

import csv
import hashlib
import json
from datetime import datetime
from urllib.request import Request, urlopen

from app.services.feeder_replay import (
    HISTORICAL_CSV,
    HISTORICAL_SOURCE,
    HISTORICAL_START,
    HISTORICAL_URL,
    SLOT,
    SLOT_COUNT,
    historical_meta_path,
)


def main() -> None:
    request = Request(HISTORICAL_URL, headers={"Accept": "application/json"})
    with urlopen(request, timeout=15) as response:
        rows = json.load(response)["data"]
    actuals = {datetime.fromisoformat(row["from"]): row["intensity"]["actual"] for row in rows}
    window = [HISTORICAL_START + i * SLOT for i in range(SLOT_COUNT)]
    if any(not isinstance(actuals.get(slot), int) or actuals[slot] < 0 for slot in window):
        raise SystemExit("NESO did not return an actual intensity for every half-hour of the replay.")

    HISTORICAL_CSV.parent.mkdir(parents=True, exist_ok=True)
    pending = HISTORICAL_CSV.with_suffix(".tmp")
    with pending.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["timestamp", "carbon_intensity_gco2_per_kwh"])
        writer.writerows((slot.isoformat(), actuals[slot]) for slot in window)
    pending.replace(HISTORICAL_CSV)

    sha256 = hashlib.sha256(HISTORICAL_CSV.read_bytes()).hexdigest()
    meta_path = historical_meta_path(HISTORICAL_CSV)
    meta_pending = meta_path.with_suffix(".tmp")
    meta_pending.write_text(
        json.dumps(
            {
                "source": HISTORICAL_SOURCE,
                "url": HISTORICAL_URL,
                "date": HISTORICAL_START.date().isoformat(),
                "sha256": sha256,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    meta_pending.replace(meta_path)
    print(f"Saved {len(window)} NESO half-hour actuals to {HISTORICAL_CSV} (meta: {meta_path})")


if __name__ == "__main__":
    main()
