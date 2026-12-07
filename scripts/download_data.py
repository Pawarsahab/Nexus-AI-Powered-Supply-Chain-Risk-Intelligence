"""Download the public datasets listed in configs/datasets.yaml into data/raw/.

Usage (from the repository root):
    python scripts/download_data.py              # all datasets with a URL
    python scripts/download_data.py dataco       # one dataset

Each file is streamed to a temporary name, its SHA-256 is checked against the
pinned value (when one is pinned), and only then renamed into place. Existing
files with a matching hash are skipped, so the script is safe to re-run.
A manifest (data/raw/<dataset>/_manifest.json) records what was downloaded.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "datasets.yaml"
CHUNK = 1024 * 1024
USER_AGENT = "nexus-data-downloader/1.0"

log = logging.getLogger("download_data")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def download_file(url: str, dest: Path, expected_sha: str | None) -> str:
    """Download url to dest, verify hash, return the actual hash."""
    if dest.exists() and expected_sha and sha256_of(dest) == expected_sha:
        log.info("skip %s (already present, hash ok)", dest.name)
        return expected_sha

    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    log.info("downloading %s", dest.name)
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
        while block := resp.read(CHUNK):
            out.write(block)

    actual = sha256_of(tmp)
    if expected_sha and actual != expected_sha:
        tmp.unlink(missing_ok=True)
        raise ValueError(
            f"SHA-256 mismatch for {dest.name}: expected {expected_sha}, got {actual}"
        )
    tmp.replace(dest)
    log.info("saved %s (%d bytes, sha256 %s)", dest.name, dest.stat().st_size, actual)
    return actual


def download_dataset(key: str, spec: dict) -> None:
    files = [f for f in spec.get("files", []) if f.get("url")]
    if not files:
        log.warning("%s: no downloadable files configured (%s)", key, spec.get("note", ""))
        return
    target = ROOT / spec["target_dir"]
    target.mkdir(parents=True, exist_ok=True)
    manifest = {
        "dataset": key,
        "title": spec.get("title"),
        "licence": spec.get("licence"),
        "landing_page": spec.get("landing_page"),
        "downloaded_at": datetime.now(timezone.utc).isoformat(),
        "files": [],
    }
    for f in files:
        dest = target / f["name"]
        actual = download_file(f["url"], dest, f.get("sha256"))
        if not f.get("sha256"):
            log.warning("%s has no pinned hash; record %s in configs/datasets.yaml", f["name"], actual)
        manifest["files"].append(
            {"name": f["name"], "sha256": actual, "size_bytes": dest.stat().st_size, "url": f["url"]}
        )
    (target / "_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["datasets"]
    wanted = argv or list(config)
    failed = []
    for key in wanted:
        if key not in config:
            log.error("unknown dataset %r; choose from %s", key, list(config))
            failed.append(key)
            continue
        try:
            download_dataset(key, config[key])
        except Exception as exc:  # report and continue with other datasets
            log.error("%s failed: %s", key, exc)
            failed.append(key)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
