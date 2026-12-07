"""Profile the raw DataCo file and write the Phase 2 data-understanding outputs.

Usage (from the repository root, after scripts/download_data.py dataco):
    python scripts/profile_dataco.py

Writes:
    reports/phase2/dataco_profile.json      every measured statistic (machine-readable)
    reports/phase2/data_quality_report.md   generated data quality report
    docs/data_dictionary.md                 curated meaning + measured stats per column
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipelines.profiling import dataco, report  # noqa: E402

log = logging.getLogger("profile_dataco")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not dataco.RAW_FILE.exists():
        log.error("missing %s; run: python scripts/download_data.py dataco", dataco.RAW_FILE)
        return 1
    t0 = time.perf_counter()
    dictionary = dataco.load_dictionary()
    df = dataco.load_raw(dictionary=dictionary)
    log.info("loaded %d rows x %d columns in %.1fs", len(df), df.shape[1], time.perf_counter() - t0)

    result = dataco.profile(df, dictionary)
    out_dir = ROOT / "reports" / "phase2"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "dataco_profile.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    (out_dir / "data_quality_report.md").write_text(report.quality_report(result), encoding="utf-8")
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "data_dictionary.md").write_text(report.data_dictionary(result, dictionary), encoding="utf-8")
    log.info("wrote reports/phase2/dataco_profile.json, reports/phase2/data_quality_report.md, "
             "docs/data_dictionary.md in %.1fs", time.perf_counter() - t0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
