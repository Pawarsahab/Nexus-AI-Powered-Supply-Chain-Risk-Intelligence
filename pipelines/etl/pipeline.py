"""Run the full ETL: raw -> staging -> core (real) -> synthetic -> validate.

The pipeline is a full refresh and is idempotent: re-running it rebuilds the same tables, and
with the same seed and inputs the synthetic data is identical (checked by tests).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from sqlalchemy import Engine

from pipelines.etl import raw_load, synthetic_load, validate
from pipelines.etl import synthetic as gen
from pipelines.etl.runs import load_run, run_sql_file

ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = Path(__file__).resolve().parent / "sql"
PIPELINE = "nexus_full_refresh"
SOURCE_REAL = "dataco_v5"
log = logging.getLogger("etl.pipeline")


class ValidationFailed(RuntimeError):
    pass


def run(engine: Engine, seed: int | None = None) -> dict:
    cfg = gen.load_config()
    seed = int(seed if seed is not None else os.getenv("NEXUS_SYNTHETIC_SEED", cfg["seed"]))
    summary: dict = {"seed": seed}

    raw_file = raw_load.RAW_FILE
    sha = raw_load.sha256_of(raw_file)
    with load_run(engine, PIPELINE, "raw_load", source_dataset=SOURCE_REAL,
                  source_file=str(raw_file.relative_to(ROOT)), source_sha256=sha) as r:
        r.rows_in = r.rows_out = raw_load.load_raw(engine, r.load_id, raw_file)
        raw_id = r.load_id
    summary["raw_rows"] = r.rows_out

    with load_run(engine, PIPELINE, "staging", source_dataset=SOURCE_REAL, params={"raw_load_id": raw_id}) as r:
        with engine.begin() as conn:
            run_sql_file(conn, SQL_DIR / "staging_dataco.sql", {"load_id": r.load_id, "raw_load_id": raw_id})
            r.rows_out = conn.exec_driver_sql("SELECT count(*) FROM staging.dataco_order_items").scalar_one()
        r.rows_in = summary["raw_rows"]

    with load_run(engine, PIPELINE, "core_real", source_dataset=SOURCE_REAL) as r:
        with engine.begin() as conn:
            run_sql_file(conn, SQL_DIR / "core_real.sql", {"load_id": r.load_id, "src": SOURCE_REAL})
            r.rows_out = conn.exec_driver_sql("SELECT count(*) FROM core.order_items").scalar_one()
        summary["core_order_items"] = r.rows_out

    with load_run(engine, PIPELINE, "synthetic", source_dataset=cfg["source_dataset"],
                  params={"seed": seed, "generator_version": cfg["generator_version"]}) as r:
        inputs = synthetic_load.read_inputs(engine)
        frames = synthetic_load.generate(cfg, seed, inputs)
        hashes = synthetic_load.write_csvs(frames)
        r.rows_out = synthetic_load.load(engine, frames, r.load_id, cfg["source_dataset"])
        summary["synthetic_rows"] = {k: len(v) for k, v in frames.items()}
        summary["synthetic_hashes"] = hashes

    with load_run(engine, PIPELINE, "validate") as r:
        results = validate.run_checks(engine, r.load_id)
        r.rows_out = len(results)
        failed = [x for x in results if not x["passed"] and x["severity"] == "error"]
        summary["checks"] = results
        if failed:
            raise ValidationFailed(f"{len(failed)} error checks failed: {[x['check'] for x in failed]}")
    with engine.begin() as conn:
        conn.exec_driver_sql("ANALYZE")
    return summary
