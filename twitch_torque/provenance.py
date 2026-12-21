"""
twitch_torque.provenance
~~~~~~~~~~~~~~~~~~~~~~~~
Who processed a recording, when, with which version and settings, and how
much of the result a person actually checked: the record a supervisor
needs to audit an analysis without sitting beside the analyst.

Three places carry it:

``<recording>_provenance.json`` (beside each trials CSV)
    Written on every export, interactive or update: tool and library
    versions, time (with UTC offset), analyst, the recording's SHA-256,
    channel, polarity, filter, every analysis setting, a count of marks
    confirmed / auto-placed and unchecked / never viewed, and the SHA-256
    of the trials CSV it wrote, so a CSV edited by hand afterwards shows.

The session JSON's ``history``
    One entry per save or update: when, who, which version, and how many
    marks changed since the previous save.

``twitch_torque_audit.csv`` (study level, from :func:`audit_study`)
    One row per recording, built from the two above and the trials CSV.

Pure apart from reading and hashing files: no Tk.
"""

from __future__ import annotations
import csv
import getpass
import hashlib
import json
import os
import platform
from datetime import datetime

from .version import SAME_OUTPUTS_AS, TOOL_VERSION

#: Who did the analysis, as entered in Settings. Blank means the computer's
#: login name is used.
ANALYST = ""

#: What a session or output written before versions were recorded is
#: reported as.
UNRECORDED_VERSION = "1.1.0 or earlier"

SIDECAR_SUFFIX = "_provenance.json"
AUDIT_FILENAME = "twitch_torque_audit.csv"

#: Mark names as saved, and as shown to people.
MARK_NAMES = {"onsets": "Onset", "offsets": "Offset",
              "mvc_onsets": "MVC_Onset", "mvc_offsets": "MVC_Offset"}


# ── Small facts ──────────────────────────────────────────────────────────────

def analyst_name() -> str:
    name = str(ANALYST or "").strip()
    if name:
        return name
    try:
        return getpass.getuser()
    except Exception:
        return ""


def now_iso() -> str:
    """Local time with its UTC offset, so times from different computers
    and time zones can be ordered."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: str, chunk: int = 4 << 20) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(chunk), b""):
                h.update(block)
    except OSError:
        return ""
    return h.hexdigest()


def file_facts(path: str, with_hash: bool = True) -> dict:
    try:
        st = os.stat(path)
    except OSError:
        return {"name": os.path.basename(path or ""), "found": False}
    out = {"name": os.path.basename(path), "size_bytes": st.st_size,
           "modified": datetime.fromtimestamp(st.st_mtime).astimezone()
           .isoformat(timespec="seconds")}
    if with_hash:
        out["sha256"] = sha256_file(path)
    return out


def library_versions() -> dict:
    out = {"python": platform.python_version()}
    for mod in ("numpy", "scipy", "pandas", "matplotlib", "neo"):
        try:
            out[mod] = __import__(mod).__version__
        except Exception:
            pass
    import importlib.util
    out["spike2_parser"] = ("rust" if importlib.util.find_spec("spike2_parser")
                            else "python")
    return out


def marks_version(session: dict) -> str:
    """The version the analyst's marks were last saved with (an update
    recomputes from the marks but does not change them)."""
    saves = [h for h in session.get("history") or [] if h.get("action") == "saved"]
    if saves and saves[-1].get("tool_version"):
        return str(saves[-1]["tool_version"])
    return str(session.get("tool_version") or UNRECORDED_VERSION)


def session_version(session: dict) -> str:
    """The version that last saved or updated *session*."""
    hist = session.get("history") or []
    if hist and hist[-1].get("tool_version"):
        return str(hist[-1]["tool_version"])
    return str(session.get("tool_version") or UNRECORDED_VERSION)


# ── Marks: what was checked ──────────────────────────────────────────────────

def unconfirmed_names(host, i) -> list:
    """Marks on trial *i* that were placed automatically and never confirmed."""
    prov = getattr(host, "provisional", ()) or ()
    return [MARK_NAMES[n] for n in MARK_NAMES
            if (i, n) in prov and i in getattr(host, n, {})]


def mark_counts(host) -> dict:
    """Totals for the provenance record."""
    n = len(host.times)
    placed = sum(len(getattr(host, k, {})) for k in MARK_NAMES)
    unconf = sum(len(unconfirmed_names(host, i)) for i in range(n))
    out = {"trials": n,
           "trials_with_twitch_marks": sum(1 for i in range(n)
                                           if i in host.onsets and i in host.offsets),
           "trials_with_mvc_marks": len(host.mvc_onsets),
           "trials_invalid": len(host.invalid_trials),
           "marks_placed": placed}
    if getattr(host, "audit_known", False):
        out["marks_auto_unconfirmed"] = unconf
        out["marks_confirmed"] = placed - unconf
        viewed = getattr(host, "viewed", set())
        out["trials_never_viewed"] = sum(1 for i in range(n) if i not in viewed)
    else:
        out["marks_auto_unconfirmed"] = "not recorded"
        out["trials_never_viewed"] = "not recorded"
    return out


def marks_changed(old: dict, new: dict) -> int:
    """How many marks differ between two saved inspector sessions
    (added, removed, moved, relabelled or flagged)."""
    old, new = old or {}, new or {}
    n = 0
    for key in ("onsets", "offsets", "mvc_onsets", "mvc_offsets", "joint_angles"):
        a, b = old.get(key) or {}, new.get(key) or {}
        for k in set(a) | set(b):
            va, vb = a.get(k), b.get(k)
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                n += abs(float(va) - float(vb)) > 1e-9
            else:
                n += va != vb
    n += len(set(old.get("invalid_trials") or []) ^ set(new.get("invalid_trials") or []))
    return n


def history_entry(action: str, previous: dict | None, new_insp: dict | None,
                  **extra) -> dict:
    e = {"at": now_iso(), "action": action, "tool_version": TOOL_VERSION,
         "analyst": analyst_name()}
    if previous is not None and new_insp is not None:
        e["marks_changed"] = marks_changed(
            (previous or {}).get("inspector_session"), new_insp)
    e.update(extra)
    return e


# ── The per-recording record ─────────────────────────────────────────────────

def build_record(host, csv_file: str, outputs: list, context: dict | None) -> dict:
    """Everything known about how this export was made. *context* comes
    from the caller (mode, channel, polarity, session facts)."""
    from . import settings as S
    ctx = dict(context or {})
    analysis = {}
    for s in S.SETTINGS:
        if s.affects_analysis:
            v = S.get(s.key)
            analysis[s.key] = {"value": v, "default": s.default,
                               "changed": v != s.default}
    rec = {
        "tool": "Twitch Torque Analyser",
        "tool_version": TOOL_VERSION,
        "processed_at": now_iso(),
        "analyst": analyst_name(),
        "mode": ctx.pop("mode", "interactive"),
        "computer": {"os": platform.platform(), **library_versions()},
        "recording": file_facts(getattr(host, "input_file", "")),
        "torque_channel": ctx.pop("torque_channel", getattr(host, "torque_channel", "")),
        "sampling_rate_hz": float(host.fs),
        "filter_settings": getattr(host, "filter_settings", {}) or {},
        "analysis_settings": analysis,
        "marks": mark_counts(host),
        "outputs": {"trials_csv": os.path.basename(csv_file),
                    "trials_csv_sha256": sha256_file(csv_file),
                    "files": sorted(os.path.basename(p) for p in outputs
                                    if p and not p.endswith(".png"))},
    }
    rec.update(ctx)
    return rec


def sidecar_path(csv_file: str) -> str:
    return csv_file[: -len("_trials.csv")] + SIDECAR_SUFFIX \
        if csv_file.endswith("_trials.csv") else csv_file + SIDECAR_SUFFIX


def write_sidecar(csv_file: str, record: dict) -> str:
    path = sidecar_path(csv_file)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, default=str)
    os.replace(tmp, path)
    return path


def read_sidecar(csv_file: str) -> dict:
    try:
        with open(sidecar_path(csv_file), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_json_atomic(path: str, data: dict):
    """Write *data* to *path* without ever leaving a half-written file:
    a session JSON is the only copy of the analyst's marks."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, path)


# ── Study audit ──────────────────────────────────────────────────────────────

AUDIT_COLUMNS = [
    "recording", "analyst", "outputs_version", "processed_at", "mode",
    "outputs_up_to_date", "marks_saved_with_version", "marks_saved_at",
    "saves", "updates", "marks_changed_last_save",
    "trials", "trials_invalid", "marks_auto_unconfirmed", "trials_never_viewed",
    "settings_changed_from_default", "trials_csv_edited_after_export",
    "recording_changed_since_export", "notes",
]


def _session_for_csv(csv_file, elsewhere=None):
    """The session saved beside a trials CSV (both naming layouts share
    the stem: <stem>_trials.csv / <stem>_session.json), or found by that
    name anywhere in the study (*elsewhere*: {filename: path})."""
    path = csv_file[: -len("_trials.csv")] + "_session.json"
    if not os.path.isfile(path) and elsewhere:
        path = elsewhere.get(os.path.basename(path), path)
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def audit_row(csv_file: str, current_columns=None, check_recording=False,
              sessions=None) -> dict:
    """One study-audit row for a trials CSV (see AUDIT_COLUMNS)."""
    from . import reprocess_currency as rc
    side = read_sidecar(csv_file)
    sess = _session_for_csv(csv_file, sessions)
    hist = sess.get("history") or []
    notes = []
    row = {"recording": os.path.basename(csv_file)[: -len("_trials.csv")]}

    row["outputs_version"] = side.get("tool_version", UNRECORDED_VERSION)
    row["processed_at"] = side.get("processed_at", "")
    row["mode"] = side.get("mode", "")
    row["analyst"] = side.get("analyst") or (hist[-1].get("analyst") if hist else "")
    saves = [h for h in hist if h.get("action") == "saved"]
    row["marks_saved_at"] = sess.get("saved_at", "")
    row["marks_saved_with_version"] = marks_version(sess) if sess else ""
    if not sess:
        row["saves"] = ""
    elif saves or sess.get("tool_version"):
        row["saves"] = len(saves)
    else:
        row["saves"] = "not recorded"
    row["updates"] = sum(h.get("action") == "updated" for h in hist) if sess else ""
    row["marks_changed_last_save"] = saves[-1].get("marks_changed", "") if saves else ""

    m = side.get("marks", {})
    for k in ("trials", "trials_invalid", "marks_auto_unconfirmed", "trials_never_viewed"):
        row[k] = m.get(k, "")
    changed = [k for k, v in (side.get("analysis_settings") or {}).items()
               if v.get("changed")]
    row["settings_changed_from_default"] = "; ".join(
        f"{k}={side['analysis_settings'][k]['value']}" for k in changed)

    want = side.get("outputs", {}).get("trials_csv_sha256")
    if want:
        row["trials_csv_edited_after_export"] = (
            "YES" if sha256_file(csv_file) != want else "no")
    else:
        row["trials_csv_edited_after_export"] = "not recorded"

    rec = side.get("recording") or {}
    if check_recording and rec.get("sha256") and sess:
        from . import reprocess as rp
        sess_dir = os.path.dirname((sessions or {}).get(
            os.path.basename(csv_file)[: -len("_trials.csv")] + "_session.json", csv_file))
        _s, src, _n = rp.resolve_source(sess, sess_dir)
        if src and os.path.isfile(src):
            row["recording_changed_since_export"] = (
                "YES" if sha256_file(src) != rec["sha256"] else "no")
        else:
            row["recording_changed_since_export"] = "recording not found"
    else:
        row["recording_changed_since_export"] = "" if rec.get("sha256") else "not recorded"

    up = row["outputs_version"] in (TOOL_VERSION, *SAME_OUTPUTS_AS)
    if current_columns is not None:
        try:
            with open(csv_file, encoding="utf-8-sig", newline="") as fh:
                header = next(csv.reader(fh), [])
            up = up and rc.classify(header, current_columns) == rc.CURRENT
        except OSError:
            up = False
    row["outputs_up_to_date"] = "yes" if up else "no"
    if not side:
        notes.append("no provenance record: exported before 1.2.0")
    if not sess:
        notes.append("no session JSON: cannot be updated")
    if isinstance(row["marks_auto_unconfirmed"], int) and row["marks_auto_unconfirmed"]:
        notes.append("exported with auto-placed marks nobody confirmed")
    row["notes"] = "; ".join(notes)
    return row


def audit_study(derivatives_root: str, current_columns=None,
                check_recording=False, write=True):
    """Audit every trials CSV under *derivatives_root*. Returns (rows, path)."""
    from .results_summary import find_trials_csvs
    from .reprocess_runner import find_sessions
    sessions = {os.path.basename(p): p for p in find_sessions(derivatives_root)}
    rows = [audit_row(p, current_columns, check_recording, sessions)
            for p in sorted(find_trials_csvs(derivatives_root))]
    path = ""
    if write and rows:
        from .naming import derivatives_base
        base = derivatives_base(derivatives_root)
        os.makedirs(base, exist_ok=True)
        path = os.path.join(base, AUDIT_FILENAME)
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=AUDIT_COLUMNS)
            w.writeheader()
            w.writerows(rows)
    return rows, path
