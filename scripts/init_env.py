"""Create or complete .env: copies missing settings from .env.example and fills empty secrets with random values.

    python scripts/init_env.py            # never changes a value that is already set, never prints one

Needs only Python itself, so it runs on a new computer before anything is installed.
"""

from __future__ import annotations

import argparse
import re
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ("POSTGRES_PASSWORD", "NEXUS_DB_APP_PASSWORD", "NEXUS_JWT_SECRET")
LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


def complete(example: str, current: str) -> tuple[str, list[str], list[str]]:
    """Returns the new text, the settings that were added and the secrets that were generated."""
    text, added, generated = current, [], []
    if not current.strip():
        text = example
    else:
        have = {m[1] for m in map(LINE.match, current.splitlines()) if m}
        extra = [ln for ln in example.splitlines() if (m := LINE.match(ln)) and m[1] not in have]
        added = [ln.split("=", 1)[0] for ln in extra]
        if extra:
            text = current.rstrip("\n") + "\n\n# Added by scripts/init_env.py\n" + "\n".join(extra) + "\n"
    out = []
    for ln in text.splitlines():
        m = LINE.match(ln)
        if m and m[1] in GENERATED and not re.sub(r"\s+#.*$", "", m[2]).strip():
            ln = f"{m[1]}={secrets.token_urlsafe(48 if m[1] == 'NEXUS_JWT_SECRET' else 24)}"
            generated.append(m[1])
        out.append(ln)
    return "\n".join(out) + "\n", added, generated


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", type=Path, default=ROOT / ".env")
    path = ap.parse_args().file
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    text, added, generated = complete((ROOT / ".env.example").read_text(encoding="utf-8"), current)
    if text != current:
        path.touch(mode=0o600)
        path.write_text(text, encoding="utf-8", newline="\n")
    print(f"{path.name}: " + ("nothing to add" if text == current else
                              f"added {', '.join(added) or 'nothing'}; generated {', '.join(generated) or 'nothing'}"))


if __name__ == "__main__":
    main()
