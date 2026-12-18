"""
twitch_torque.batch_defaults
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
What a file is analysed WITH, and whether it can be.

Two defaults, and a check that says in advance which files cannot honour
them. Both matter more in a batch than in a single file: analysing the
wrong channel, or a different set of stim codes per file, produces a
complete and entirely plausible set of numbers, so the failure is silent
unless something looks for it.

Exposed in Settings; changing them there writes straight into this module.
"""

from __future__ import annotations
import os

#: Selected automatically when a file contains it.
PREFERRED_TORQUE_CHANNEL = "RawTorque"

#: Ticked on load when present; everything else unticked.
DEFAULT_STIM_CODES = "A,F"


def wanted_codes() -> list:
    """DEFAULT_STIM_CODES as a list, blanks removed."""
    return [c.strip() for c in str(DEFAULT_STIM_CODES).split(",") if c.strip()]


def choose_channel(names):
    """(chosen, ok). Falls back to the first channel and says it did.

    Matched case-insensitively, because a channel renamed only in case is
    the same signal, and refusing it would send the analyst hunting.
    """
    names = list(names or [])
    if not names:
        return None, False
    want = str(PREFERRED_TORQUE_CHANNEL).strip().lower()
    for n in names:
        if str(n).strip().lower() == want:
            return n, True
    return names[0], False


def choose_codes(available, saved=None):
    """(ticked, missing). A saved per-file selection always wins.

    *saved* is what this file was analysed with before. Honouring it over
    the default is what stops a re-open quietly changing the analysis.
    """
    available = list(available or [])
    if saved:
        keep = [c for c in available if c in set(saved)]
        return keep, [c for c in saved if c not in set(available)]
    want = wanted_codes()
    ticked = [c for c in available if c in set(want)]
    missing = [c for c in want if c not in set(available)]
    return ticked, missing


# ── Pre-batch readiness check ────────────────────────────────────────────

def inspect_file(path):
    """What a file offers, without loading any waveform data.

    Reads channel names and event codes only. Loading the torque signal for
    a readiness check would take seconds per file and hundreds of megabytes
    for no benefit; the question is what the file CONTAINS, not what is in
    it.
    """
    rec = dict(path=path, file=os.path.basename(path), error="",
               channels=[], sources=[], codes=[],
               channel=None, channel_ok=False,
               ticked=[], missing=[])
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".smr":
            import neo
            r = neo.io.Spike2IO(path, try_signal_grouping=False)
            seg = r.read_block(lazy=True).segments[0]
            rec["channels"] = [str(s.name) for s in seg.analogsignals]
            for e in seg.events:
                if e.shape[0] == 0:
                    continue
                rec["sources"].append(str(e.name))
                ee = e.load()
                for lab in {str(x) for x in ee.labels}:
                    c = chr(int(lab)) if lab.isdigit() else lab
                    if c not in rec["codes"]:
                        rec["codes"].append(c)
        else:
            from .io import parse_file
            channel_data, sources, _fs, stim_data = parse_file(path)
            rec["channels"] = list(channel_data.keys())
            rec["sources"] = list(sources or [])
            for codes in (stim_data or {}).values():
                for c in codes:
                    if c not in rec["codes"]:
                        rec["codes"].append(c)
    except Exception as exc:
        rec["error"] = f"{type(exc).__name__}: {exc}"
        return rec

    rec["codes"].sort()
    rec["channel"], rec["channel_ok"] = choose_channel(rec["channels"])
    rec["ticked"], rec["missing"] = choose_codes(rec["codes"])
    return rec


def problems(rec) -> list:
    """Human-readable reasons this file is not batch-ready."""
    out = []
    if rec["error"]:
        out.append(f"unreadable: {rec['error']}")
        return out
    if not rec["channels"]:
        out.append("no analogue channels")
    elif not rec["channel_ok"]:
        out.append(f"no {PREFERRED_TORQUE_CHANNEL!r} channel; "
                   f"would use {rec['channel']!r}")
    if not rec["sources"]:
        out.append("no event channels")
    if rec["missing"]:
        out.append(f"missing stim code(s): {', '.join(rec['missing'])}")
    if not rec["ticked"]:
        out.append("none of the default stim codes are present")
    return out
