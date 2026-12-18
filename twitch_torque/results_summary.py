"""
twitch_torque.results_summary
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Read back the exported trials CSVs and say whether they look right.

This fills the gap between per-file inspection and Stage 2: without it, the
first time anyone sees aggregate numbers is in the group analysis, which is
too late to notice that a dozen files silently produced no VA.

Reads what was EXPORTED. It does not recompute from the recordings, so it
reflects the settings each file was exported with, not what today's settings
would produce. That is the honest thing for a summary to show, and the
export log records the settings each run used.

Pure: a folder in, a dict out. No Tk.
"""

from __future__ import annotations
import csv
import os
from collections import Counter

from . import reprocess_currency as _rc

def bare(col: str) -> str:
    """Column name without its ' (unit)' suffix."""
    s = str(col).strip()
    return s.split(" (")[0].strip() if " (" in s else s


def find_trials_csvs(derivatives_root: str) -> list:
    """Every trials CSV, new layout or legacy prefixed name."""
    from . import naming
    hits = []
    for dirpath, _dirs, files in os.walk(derivatives_root or ""):
        for fn in files:
            if naming.is_trials_csv(fn):
                hits.append(os.path.join(dirpath, fn))
    return sorted(hits)


def _floats(rows, idx):
    out = []
    for r in rows:
        if idx is None or idx >= len(r):
            continue
        v = r[idx].strip()
        if not v:
            continue
        try:
            out.append(float(v))
        except ValueError:
            pass
    return out


def _stats(vals):
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    mid = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    return dict(n=n, mean=sum(s) / n, median=mid, lo=s[0], hi=s[-1])


def scan_file(path, current_columns) -> dict:
    """Summarise one trials CSV."""
    rec = dict(path=path, file=os.path.basename(path), error="",
               n_trials=0, currency=_rc.ABSENT, missing=[],
               quality=Counter(), warnings=Counter(),
               va=None, va_corr=None, plateau=None, n_va=0, below_thr=0,
               va_values=[], va_corr_values=[], plateau_values=[])
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.reader(fh))
    except Exception as exc:
        rec["error"] = f"unreadable: {exc}"
        return rec
    if not rows:
        rec["error"] = "empty file"
        return rec

    header, body = rows[0], rows[1:]
    rec["n_trials"] = len(body)
    rec["missing"] = _rc.missing_columns(header, current_columns)
    rec["currency"] = _rc.classify(header, current_columns)

    idx = {bare(h): i for i, h in enumerate(header)}

    q = idx.get("Overall_Quality")
    if q is not None:
        for r in body:
            if q < len(r):
                rec["quality"][r[q].strip() or "(blank)"] += 1

    w = idx.get("VA_Warning")
    if w is not None:
        for r in body:
            if w < len(r):
                txt = r[w].strip()
                if txt:
                    # One trial can carry several; count each reason.
                    for part in txt.split(";"):
                        rec["warnings"][part.strip()] += 1

    # Per-trial values are kept so the study-wide statistics can be pooled
    # from trials, not from per-file means.
    rec["va_values"] = _floats(body, idx.get("VA_percent"))
    rec["va_corr_values"] = _floats(body, idx.get("VA_percent_corrected"))
    rec["plateau_values"] = _floats(body, idx.get("Plateau_Ratio"))
    rec["va"] = _stats(rec["va_values"])
    rec["n_va"] = len(rec["va_values"])
    rec["va_corr"] = _stats(rec["va_corr_values"])
    rec["plateau"] = _stats(rec["plateau_values"])
    return rec


def scan(derivatives_root, current_columns, plateau_threshold=None) -> dict:
    """Summarise every exported trials CSV under *derivatives_root*."""
    files = [scan_file(p, current_columns)
             for p in find_trials_csvs(derivatives_root)]

    quality, warnings, currency = Counter(), Counter(), Counter()
    va_all, va_corr_all, plateau_all = [], [], []
    n_trials = 0

    for f in files:
        if f["error"]:
            currency["unreadable"] += 1
            continue
        currency[f["currency"]] += 1
        n_trials += f["n_trials"]
        quality.update(f["quality"])
        warnings.update(f["warnings"])
        va_all.extend(f["va_values"])
        va_corr_all.extend(f["va_corr_values"])
        plateau_all.extend(f["plateau_values"])

    below = None
    if plateau_threshold is not None and plateau_all:
        below = sum(1 for v in plateau_all if v < plateau_threshold)

    # How far apart the two VA columns run, which is the question the
    # plateau correction exists to answer.
    divergence = None
    if va_all and va_corr_all:
        divergence = (sum(va_corr_all) / len(va_corr_all)
                      - sum(va_all) / len(va_all))

    return dict(
        root=derivatives_root,
        files=files,
        n_files=len(files),
        n_trials=n_trials,
        currency=currency,
        quality=quality,
        warnings=warnings,
        va=_stats(va_all),
        va_corr=_stats(va_corr_all),
        plateau=_stats(plateau_all),
        n_below_threshold=below,
        plateau_threshold=plateau_threshold,
        va_divergence=divergence,
    )
