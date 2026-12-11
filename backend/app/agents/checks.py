"""Number and citation check for agent answers (FR-G-3, FR-G-4).

Every number the writer puts in an answer must be a rounding (or truncation) of a value the tools returned (as written, or
x100 when the tool value is a fraction and the answer writes a percentage), a number in the question, or a
small count (0 to 10) or a year. Every line that carries such a number must cite the tool result it comes from as [T#].
"""

from __future__ import annotations

import re

_UNI = str.maketrans({"【": "[", "】": "]", "［": "[", "］": "]", "‑": "-", "‐": "-", "–": "-", "—": "-", "−": "-", " ": " ",
                      " ": " ", " ": " ", " ": " "})
_TAG = re.compile(r"\[\s*T\s*(\d+)\s*\]")


def tidy_tags(s: str) -> str:
    """'[ T1 ]' or '【T1】' -> '[T1]' (after normalise)."""
    return _TAG.sub(lambda m: f"[T{m.group(1)}]", normalise(s))
_NUM = re.compile(r"(?<![\w.])(?<![A-Za-z]-)(\d[\d,]*(?:\.\d+)?)(\s*%|\s*(?:k|K|thousand|M|m|million|bn|billion)\b)?")
_MULT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9}


def normalise(s: str) -> str:
    return s.translate(_UNI)


def written_numbers(s: str) -> list[tuple[str, float, float, bool]]:
    """(text, value, tolerance, is_percent) for each number in s, citation tags removed."""
    out = []
    for m in _NUM.finditer(_TAG.sub(" ", s)):
        raw, suf = m.group(1), (m.group(2) or "").strip()
        try:
            v = float(raw.replace(",", ""))
        except ValueError:
            continue
        dec = len(raw.split(".")[1]) if "." in raw else 0
        mult = _MULT.get(suf.lower(), 1.0) if suf and suf != "%" else 1.0
        out.append((m.group(0).strip(), v * mult, 10 ** -dec * mult + 1e-9, suf == "%"))   # rounding or truncation
    return out


def tool_values(obj) -> list[float]:
    """Every number inside tool results, including numbers inside strings (dates, codes)."""
    vals: list[float] = []

    def walk(o):
        if isinstance(o, bool) or o is None:
            return
        if isinstance(o, (int, float)):
            vals.append(float(o))
        elif isinstance(o, str):
            vals.extend(v for _, v, _, _ in written_numbers(o))
        elif isinstance(o, dict):
            for x in o.values():
                walk(x)
        elif isinstance(o, (list, tuple)):
            for x in o:
                walk(x)
    walk(obj)
    return vals


def supported(v: float, tol: float, pct: bool, allowed: list[float]) -> bool:
    for a in allowed:
        a = abs(a)
        if abs(v - a) <= tol:
            return True
        if a <= 1.5 and abs(v - a * 100) <= tol:          # 0.648 written as 64.8 (%)
            return True
    return False


# Numbers the user wrote as a name for something ("order #45231", "SKU 12345", "S-115-789"), not as an amount.
_ID = re.compile(r"(?:#\s*|\b(?:sku|item|po|order|shipment|product|warehouse|invoice|number|no\.)[\s#:-]*|[A-Za-z]-)(\d[\d-]*)", re.I)
_WINDOW = re.compile(r"\b(\d+)[\s-]*(?:day|week|month|hour|year)s?\b", re.I)


def without_names(line: str, question: str) -> str:
    """The line without the identifiers and time spans ("30-day") that it repeats from the question. An answer may say
    "there is no order #45231" without a source; every other number still needs one."""
    q = normalise(question)
    names = {m.group(1).strip("-") for rx in (_ID, _WINDOW) for m in rx.finditer(q)}
    for n in sorted(names, key=len, reverse=True):
        line = re.sub(rf"(?:(?<=#)|(?<=-)|(?<![\w.,])){re.escape(n)}(?![\d.,]*\d|\s*%)", " ", line)
    return line


def check(answer: str, results: list[dict], question: str) -> list[str]:
    """Problems with a drafted answer; empty means it passes. `results` are the compact tool results (T1..Tn)."""
    ans = normalise(answer)
    probs: list[str] = []
    allowed = tool_values(results) + [v for _, v, _, _ in written_numbers(question)]
    n = len(results)
    for t in {int(x) for x in _TAG.findall(ans)}:
        if not 1 <= t <= n:
            probs.append(f"cites T{t}, which does not exist")
    for line in [ln for ln in ans.splitlines() if ln.strip()]:
        nums = [(w, v, tol, p) for w, v, tol, p in written_numbers(without_names(line, normalise(question)))
                if not (float(v).is_integer() and "." not in w and not p and (v <= 10 or 1990 <= v <= 2100))]
        bad = [w for w, v, tol, p in nums if not supported(v, tol, p, allowed)]
        if bad:
            probs.append("numbers not found in the tool results: " + ", ".join(bad[:6]))
        if nums and not _TAG.search(line):
            probs.append(f"a line with figures has no [T#] citation: {line.strip()[:80]}")
    return probs
