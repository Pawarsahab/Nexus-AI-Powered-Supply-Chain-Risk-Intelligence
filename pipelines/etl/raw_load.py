"""Step 1: copy the DataCo CSV into raw.dataco_supply_chain without changing any value.

Only the header is mapped to snake_case names (configs/dataco_dictionary.yaml).
Values are streamed with PostgreSQL COPY as text, plus load_id and the 1-based source row number.
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from sqlalchemy import Engine, text

from pipelines.profiling.dataco import RAW_FILE, load_dictionary

ENCODING = "latin-1"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_raw(engine: Engine, load_id: int, path: Path = RAW_FILE) -> int:
    mapping = {d["source"]: d["column"] for d in load_dictionary()}
    with path.open("r", encoding=ENCODING, newline="") as fh:
        reader = csv.reader(fh)
        header = [h.strip() for h in next(reader)]
        missing = set(mapping) - set(header)
        unknown = set(header) - set(mapping)
        if missing or unknown:
            raise ValueError(f"schema drift in {path.name}: missing={sorted(missing)} unexpected={sorted(unknown)}")
        columns = [mapping[h] for h in header]
        copy_sql = (f"COPY raw.dataco_supply_chain (load_id, source_row, {', '.join(columns)}) "
                    "FROM STDIN")
        n = 0
        raw_conn = engine.raw_connection()
        try:
            with raw_conn.cursor() as cur:
                cur.execute("TRUNCATE raw.dataco_supply_chain")
                with cur.copy(copy_sql) as copy:
                    for row in reader:
                        n += 1
                        # empty strings stay empty strings: raw keeps the file as published
                        copy.write_row([load_id, n, *row])
            raw_conn.commit()
        finally:
            raw_conn.close()
    with engine.connect() as conn:
        loaded = conn.execute(text("SELECT count(*) FROM raw.dataco_supply_chain WHERE load_id=:l"),
                              {"l": load_id}).scalar_one()
    if loaded != n:
        raise RuntimeError(f"raw load mismatch: read {n} rows, table has {loaded}")
    return n
