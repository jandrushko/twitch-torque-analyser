"""
twitch_torque.group
~~~~~~~~~~~~~~~~~~~
Stage 2, group analysis, without a window: find every trials CSV in a
study, keep the study design (group columns and each session's values), and
build the group-level files.

  twitch_torque_group_trials.csv            one row per trial, all sessions
  twitch_torque_group_summary.csv           mean and SD per participant x
                                            session x limb x StimCode x
                                            TrialType x JointAngle, without
                                            INVALID or FLAG trials
  twitch_torque_group_summary_allflags.csv  the same with FLAG trials kept

The desktop's Stage 2 tab (stage2.py) and the browser edition both call
these, so the two build identical files.
"""

from __future__ import annotations
import json
import os
import pathlib

import numpy as np
import pandas as pd

from . import naming as _naming

DESIGN_FILE = "twitch_torque_study_design.json"
GROUP_TRIALS = "twitch_torque_group_trials.csv"
GROUP_SUMMARY = "twitch_torque_group_summary.csv"
GROUP_SUMMARY_ALL = "twitch_torque_group_summary_allflags.csv"


# Columns that are NEVER summarised (identifiers, flags, timestamps, text)
_NON_METRIC_COLS = {
    'Index', 'StimCode', 'StimTime', 'StimTime (s)',
    'JointAngle', 'Trial_Invalid', 'Overall_Quality',
    'Plateau_Warning', 'MVC_Submaximal_Flag',
    'Participant', 'Session', 'Limb',
    # time-stamp columns — meaningful but not averaged
    'MVC_Onset', 'MVC_Onset (s)', 'MVC_Offset', 'MVC_Offset (s)',
    'Onset', 'Onset (s)', 'Offset', 'Offset (s)',
    'PeakTime', 'PeakTime (s)',
    'FWHM_start', 'FWHM_start (s)', 'FWHM_end', 'FWHM_end (s)',
    # VA audit columns: which trial was the control, and how far away it
    # was. Diagnostics, not results, so never averaged.
    'VA_Control_Index', 'VA_Control_Gap', 'VA_Control_Gap (s)',
    'TrialType',
    # Where the joint was (position channel units): sorts trials, not a result.
    'JointPosition', 'JointPosition (position channel units)',
}


def trial_type(df: 'pd.DataFrame') -> 'pd.Series':
    """'superimposed' for trials with an MVC onset marked, else 'resting'.

    The same stimulus code is often used for both (in the development dataset code F
    covers 145 resting and 101 superimposed twitches), so summarising by
    code alone would average SIT with resting twitches.
    """
    import pandas as _pd
    col = next((c for c in ('MVC_Onset (s)', 'MVC_Onset') if c in df.columns),
               None)
    if col is None:
        return _pd.Series('resting', index=df.index)
    has_mvc = _pd.to_numeric(df[col], errors='coerce').notna()
    return has_mvc.map({True: 'superimposed', False: 'resting'})


def _metric_cols_from_df(df: 'pd.DataFrame') -> list:
    """
    Return all numeric columns in *df* that are not identifiers/flags.
    Works regardless of whether column names have unit suffixes or not.
    """
    numeric = df.select_dtypes(include='number').columns.tolist()
    return [c for c in numeric if c not in _NON_METRIC_COLS]


def derivatives_dir(root_dir: str) -> str:
    """The derivatives folder for *root_dir* (a study root or the folder itself)."""
    candidate = os.path.join(root_dir, "derivatives")
    return candidate if os.path.isdir(candidate) else root_dir


def scan_study(deriv_dir: str) -> list:
    """One row per trials CSV under *deriv_dir*: participant, session and
    limb (from the folders, else the file name), the stim codes and joint
    angles it holds, its trial count, and its path (``_csv_path``)."""
    found = []
    for dirpath, dirnames, filenames in os.walk(deriv_dir):
        # Folders in name order, so the list is the same on every system
        # (macOS lists a folder's entries in its own order).
        dirnames.sort()
        for fn in sorted(filenames):
            # naming.is_trials_csv, not a literal prefix. Outputs now
            # lead with the recording name and sit in a 'beh' folder,
            # so a startswith("twitch_torque_") test would have found
            # nothing and reported an empty study.
            if _naming.is_trials_csv(fn):
                csv_path = os.path.join(dirpath, fn)
                # Parse BIDS fields from folder path
                parts = pathlib.Path(dirpath).parts
                _sub  = next((p for p in parts if p.startswith("sub-")), "")
                _ses  = next((p for p in parts if p.startswith("ses-")), "")
                # Also try parsing from filename itself as fallback
                fn_parts = fn.split("_")
                if not _sub:
                    _sub = next((p for p in fn_parts if p.startswith("sub-")), "")
                if not _ses:
                    _ses = next((p for p in fn_parts if p.startswith("ses-")), "")

                # Parse limb from folder or filename
                _limb = next((p.split("-", 1)[1] for p in fn_parts
                              if p.startswith("limb-")), "")

                # Read stim codes and joint angles from the CSV header
                stim_codes   = []
                joint_angles = []
                n_trials     = 0
                try:
                    df_peek = pd.read_csv(csv_path, nrows=500)
                    if "StimCode" in df_peek.columns:
                        stim_codes = sorted(df_peek["StimCode"].dropna().unique().tolist())
                    if "JointAngle" in df_peek.columns:
                        joint_angles = sorted(df_peek["JointAngle"].dropna().unique().tolist())
                    n_trials = len(df_peek)
                except Exception:
                    pass

                found.append({
                    "include":      True,
                    "participant":  _sub,
                    "session":      _ses,
                    "limb":         _limb,
                    "stim_codes":   ", ".join(str(s) for s in stim_codes),
                    "joint_angles": ", ".join(str(a) for a in joint_angles),
                    "n_trials":     n_trials,
                    "_csv_path":    csv_path,
                    "_filename":    fn,
                })
    return found


def merge_rows(existing: list, found: list, group_cols: list) -> list:
    """A fresh scan, keeping the group values already given to sessions
    that were in the previous scan (matched on participant, session, limb)."""
    # Merge: preserve existing group assignments for known sessions
    existing = {(r["participant"], r["session"], r.get("limb", "")): r
                for r in existing}
    merged = []
    for row in found:
        key = (row["participant"], row["session"], row.get("limb", ""))
        if key in existing:
            old = existing[key].copy()
            old.update({k: v for k, v in row.items()
                        if not k.startswith("_")
                        and k not in group_cols})
            old["_csv_path"] = row["_csv_path"]
            old["_filename"] = row["_filename"]
            merged.append(old)
        else:
            for gc in group_cols:
                row[gc["name"]] = ""
            merged.append(row)
    merged.sort(key=lambda r: (r["participant"], r["session"], r.get("limb", "")))
    return merged


def design_dict(group_cols: list, group_vals: dict, rows: list) -> dict:
    """The study design as saved in twitch_torque_study_design.json."""
    return {
        "group_columns": group_cols,
        "group_values":  group_vals,
        "assignments": [
            {k: v for k, v in row.items() if not k.startswith("_")}
            for row in rows
        ],
    }


def save_design(deriv_dir: str, group_cols: list, group_vals: dict, rows: list) -> str:
    path = os.path.join(deriv_dir, DESIGN_FILE)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(design_dict(group_cols, group_vals, rows), fh, indent=2)
    return path


def load_design(path: str):
    """(group_cols, group_vals, rows) from a saved design file."""
    with open(path, encoding="utf-8") as fh:
        design = json.load(fh)
    return (design.get("group_columns", []), design.get("group_values", {}),
            design.get("assignments", []))


def build_group_outputs(rows: list, group_cols: list, deriv_dir: str) -> dict:
    """Write the three group files for the included *rows* into *deriv_dir*.

    Returns dict(trials_path, summary_path, summary_all_path, n_sessions,
    n_trials, n_summary, skipped). Raises ValueError when nothing is
    included or no CSV could be read."""
    included = [r for r in rows if r.get("include", True)]
    if not included:
        raise ValueError("No sessions are included.")
    group_col_names = [gc["name"] for gc in group_cols]
    all_frames  = []
    skipped     = []

    for row in included:
        csv_path = row.get("_csv_path", "")
        if not csv_path or not os.path.isfile(csv_path):
            skipped.append(f"{row.get('participant','?')}/{row.get('session','?')} — CSV not found")
            continue
        try:
            df = pd.read_csv(csv_path)
        except Exception as e:
            skipped.append(f"{row.get('participant','?')}: {e}")
            continue
        if df.empty:
            skipped.append(f"{row.get('participant','?')} — empty CSV")
            continue

        # Prepend identity + design columns (right-to-left insertion)
        for gc_name in reversed(group_col_names):
            df.insert(0, gc_name, row.get(gc_name, ""))
        df.insert(0, "Limb",        row.get("limb", ""))
        df.insert(0, "Session",     row.get("session", ""))
        df.insert(0, "Participant", row.get("participant", ""))

        all_frames.append(df)

    if not all_frames:
        raise ValueError("No session CSVs could be loaded. Ensure Stage 1 has "
                         "been completed." + "".join("\n" + k for k in skipped))

    # ── 1. Trial-level file ───────────────────────────────────────────────
    trials_df = pd.concat(all_frames, axis=0, ignore_index=True, sort=False)
    trials_df.insert(trials_df.columns.get_loc("Index")
                     if "Index" in trials_df.columns else 0,
                     "TrialType", trial_type(trials_df))

    id_cols = ["Participant", "Session", "Limb"] + group_col_names
    sort_cols = [c for c in id_cols + ["StimCode", "TrialType",
                                       "JointAngle", "Index"]
                 if c in trials_df.columns]
    trials_df = trials_df.sort_values(sort_cols).reset_index(drop=True)

    trials_path = os.path.join(deriv_dir, GROUP_TRIALS)
    trials_df.to_csv(trials_path, index=False)

    # ── 2. Summary files (mean ± SD) ──────────────────────────────────────
    by_cols = [c for c in id_cols + ["StimCode", "TrialType", "JointAngle"]
               if c in trials_df.columns]

    # Base: exclude INVALID trials from both summaries
    valid_df = (trials_df[trials_df["Trial_Invalid"].ne("INVALID")]
                if "Trial_Invalid" in trials_df.columns
                else trials_df.copy())

    # Clean: also exclude FLAG trials (poor MVC quality)
    clean_df = (valid_df[valid_df["Overall_Quality"].ne("FLAG")]
                if "Overall_Quality" in valid_df.columns
                else valid_df.copy())

    metric_cols = _metric_cols_from_df(valid_df)

    def _make_summary(data):
        rows_out = []
        for keys, grp in data.groupby(by_cols, dropna=False):
            if not isinstance(keys, tuple):
                keys = (keys,)
            row_out = dict(zip(by_cols, keys))
            row_out["N_trials"] = len(grp)
            for mc in metric_cols:
                col_data = pd.to_numeric(grp[mc], errors="coerce")
                valid    = col_data.dropna()
                row_out[f"{mc}_mean"]    = round(float(valid.mean()), 6) if len(valid) else np.nan
                row_out[f"{mc}_SD"]      = round(float(valid.std()),  6) if len(valid) > 1 else np.nan
                row_out[f"{mc}_N_valid"] = len(valid)
            rows_out.append(row_out)
        return pd.DataFrame(rows_out)

    # Clean summary — no INVALID, no FLAG
    summary_df   = _make_summary(clean_df)
    summary_path = os.path.join(deriv_dir, GROUP_SUMMARY)
    summary_df.to_csv(summary_path, index=False)

    # All-flags summary — no INVALID but FLAG rows included
    summary_all_df   = _make_summary(valid_df)
    summary_all_path = os.path.join(deriv_dir, GROUP_SUMMARY_ALL)
    summary_all_df.to_csv(summary_all_path, index=False)
    return dict(trials_path=trials_path, summary_path=summary_path,
                summary_all_path=summary_all_path, n_sessions=len(all_frames),
                n_trials=len(trials_df), n_summary=len(summary_df),
                skipped=skipped)
