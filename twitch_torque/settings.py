"""
twitch_torque.settings
~~~~~~~~~~~~~~~~~~~~~~
One place to see and change the tunable constants, and one place that
records which values were actually used.

Why provenance matters here
---------------------------
Some of these are not preferences, they are analysis decisions.
PLATEAU_MIN_RATIO sets Overall_Quality, and Stage 2 drops flagged trials
from the primary group summary, so changing it changes which data reach the
result. A control that can be nudged after seeing group results, leaving no
trace, turns a documented decision into an undocumented one.

So every setting marked `affects_analysis` is stamped into the metric
definitions file written beside each trials CSV, and into the session JSON.
The value used travels with the data and can be checked afterwards. Change
them freely, but change them deliberately and before you look at results.

Values are held in the modules that use them; this module reads and writes
those module attributes rather than keeping a second copy that could drift.
"""

from __future__ import annotations
import json
import os
from datetime import datetime

CONFIG_NAME = "twitch_torque_settings.json"


class Setting:
    def __init__(self, key, label, module, attr, kind, default,
                 group, note, affects_analysis=False, choices=None,
                 lo=None, hi=None):
        self.key = key
        self.label = label
        self.module = module          # dotted, relative to this package
        self.attr = attr
        self.kind = kind              # 'float' | 'int' | 'bool'
        self.default = default
        self.group = group
        self.note = note
        self.affects_analysis = affects_analysis
        self.choices = choices
        self.lo, self.hi = lo, hi


SETTINGS = [
    # ── Voluntary activation ─────────────────────────────────────────────
    Setting('plateau_min_ratio', 'Plateau minimum ratio',
            'exporter_va_v2', 'PLATEAU_MIN_RATIO', 'float', 0.80,
            'Voluntary activation',
            'Below this, Plateau_Warning fires and Overall_Quality becomes '
            'FLAG, which removes the trial from the primary Stage 2 summary. '
            'On this study 0.90 excluded 26% of trials, 0.80 excludes ~9%. '
            'Set it before you look at group results.',
            affects_analysis=True, lo=0.0, hi=1.0),

    Setting('va_gap_min', 'Control twitch: min gap after MVC offset (s)',
            'exporter_va_v2', 'VA_CONTROL_GAP_MIN_S', 'float', 1.0,
            'Voluntary activation',
            'A control twitch closer than this is treated as a duplicate '
            'trigger rather than a protocol event.',
            affects_analysis=True, lo=0.0, hi=60.0),

    Setting('va_gap_max', 'Control twitch: max gap after MVC offset (s)',
            'exporter_va_v2', 'VA_CONTROL_GAP_MAX_S', 'float', 12.0,
            'Voluntary activation',
            'Potentiation decays, so a control twitch delivered long after '
            'the MVC is not a valid denominator. Observed range in this '
            'study was 1.8 to 8.4 s against a 5 s protocol target.',
            affects_analysis=True, lo=0.0, hi=120.0),

    Setting('va_corr_use_post_peak', 'Correction uses post-stim peak too',
            'exporter_va_v2', 'VA_CORR_USE_POST_PEAK', 'bool', True,
            'Voluntary activation',
            'When on, peak MVC torque for the Strojnik-Komi correction is '
            'max(PreMVCPeak, PostMVCPeak). If the participant exceeded the '
            'pre-stimulus peak after the twitch, the stimulus was clearly '
            'not delivered at maximum.',
            affects_analysis=True),

    Setting('submaximal_threshold', 'Submaximal MVC flag (% of best)',
            'exporter_va_v2', 'VA_SUBMAXIMAL_THRESHOLD', 'float', 90.0,
            'Voluntary activation',
            'PreMVCPeak below this percentage of the best MVC at the same '
            'joint angle is flagged. Compared within a file only.',
            affects_analysis=True, lo=0.0, hi=100.0),

    Setting('pre_twitch_va_error_limit', 'MVC ramp note before twitch (VA points)',
            'exporter_va_v2', 'PRE_TWITCH_VA_ERROR_LIMIT', 'float', 4.0,
            'Voluntary activation',
            'A superimposed twitch whose voluntary torque was still rising or '
            'falling over the preceding 400 ms gets a note in VA_Warning when '
            'that ramp, continued through the twitch, would move VA by more '
            'than this many points (PreTwitch_VA_Error). In VA points so one '
            'value suits any muscle. Below about 3 points the slope is within '
            'normal plateau wobble. Does not change Overall_Quality.',
            affects_analysis=True, lo=0.0, hi=100.0),

    # ── Signal handling ──────────────────────────────────────────────────
    Setting('filter_lp', 'Default low-pass (Hz, 0 = off)',
            'filters', None, 'float', 50.0, 'Signal handling',
            'Applied to every file unless changed in Configure filter. '
            'Twitch torque is far slower than 50 Hz, so this removes '
            'transducer and mains noise without touching the signal.',
            affects_analysis=True, lo=0.0, hi=2000.0),

    Setting('filter_hp', 'Default high-pass (Hz, 0 = off)',
            'filters', None, 'float', 0.0, 'Signal handling',
            'Normally 0. Torque has real DC content, so high-pass filtering '
            'removes part of the measurement.',
            affects_analysis=True, lo=0.0, hi=2000.0),

    Setting('filter_order', 'Default filter order',
            'filters', None, 'int', 2, 'Signal handling',
            'Butterworth order, applied zero-phase (filtfilt), so the '
            'effective order is double and there is no phase shift.',
            affects_analysis=True, lo=1, hi=8),

    Setting('contraction_fraction', 'On-contraction level (fraction of range)',
            'levels', 'CONTRACTION_FRACTION', 'float', 0.10,
            'Signal handling',
            'A stimulus counts as landing on a contraction when the torque in '
            'the 0.5 s before it is more than this fraction of the '
            "recording's range above the local resting level. It then opens "
            'in the MVC view and gets MVC-aware provisional marks instead of '
            'resting-twitch ones. Relative, so it suits any muscle, '
            'dynamometer and offset. It only chooses the view and the '
            'provisional marks: whether a metric treats a trial as '
            'superimposed depends on its MVC marks.',
            affects_analysis=False, lo=0.01, hi=0.9),

    # ── Workflow ─────────────────────────────────────────────────────────
    Setting('auto_apply_flip', 'Auto-apply polarity when unambiguous',
            'flip_polarity_v2', 'AUTO_APPLY_WHEN_DECISIVE', 'bool', True,
            'Workflow',
            'Skips the Flip signal? dialog when the excursion comparison is '
            'decisive. The call is made on excursion from the RESTING level, '
            'not the largest raw value, so an offset trace cannot fool it. '
            'On this study the rule was correct on 35 of 35 files and only '
            'one was ambiguous enough to still prompt. The decision is '
            'recorded in the session either way.'),

    Setting('auto_place_markers', 'Auto-place provisional markers',
            'inspector_model', 'AUTO_PLACE_DEFAULT', 'bool', True,
            'Workflow',
            'Places dotted provisional marks on arrival at each trial. They '
            'become solid only when you drag or click them.'),

    # ── Batch defaults ───────────────────────────────────────────────────
    # These decide what a file is analysed WITH, so they are as much an
    # analysis setting as a convenience. A batch that quietly analysed the
    # wrong channel, or a different set of stim codes per file, would
    # produce a complete and entirely plausible set of numbers.
    Setting('preferred_torque_channel', 'Preferred torque channel',
            'batch_defaults', 'PREFERRED_TORQUE_CHANNEL', 'str', 'RawTorque',
            'Batch defaults',
            'Selected automatically when a file contains it. If it is '
            'absent the first channel is used and the load is flagged, '
            'because the wrong channel analyses cleanly and silently.',
            affects_analysis=True),

    Setting('default_stim_codes', 'Default stim codes (comma separated)',
            'batch_defaults', 'DEFAULT_STIM_CODES', 'str', 'A,F',
            'Batch defaults',
            'Ticked on load when present; every other code is unticked. '
            'A = singlet, F = doublet in this protocol. A saved selection '
            'for a file always wins over this default.',
            affects_analysis=True),

    # ── Record keeping ───────────────────────────────────────────────────
    Setting('analyst', 'Analyst name or initials',
            'provenance', 'ANALYST', 'str', '',
            'Record keeping',
            'Written into every session, provenance record, export log line '
            'and figure, so a supervisor can see who analysed what. Blank '
            "uses this computer's login name."),
]

BY_KEY = {s.key: s for s in SETTINGS}

# Settings earlier versions had and this one does not. A study's settings
# file saved before they went still holds them; on opening it the analyst is
# told what replaced each one and what its saved value had decided, instead
# of being warned about an unknown entry. Apply & save in Settings rewrites
# the file without them.
#   key: (label it had, version that retired it, replacement key, what it did)
RETIRED = {
    "baseline_threshold": (
        "Superimposed baseline threshold (Nm)", "1.2.0", "contraction_fraction",
        "It chose only which view a stimulus opened in and where the "
        "provisional marks went, so no result depends on it."),
    "pre_twitch_slope_limit": (
        "MVC slope note before twitch (Nm/s)", "1.2.0", "pre_twitch_va_error_limit",
        "It decided only which superimposed twitches got a note in VA_Warning, "
        "never Overall_Quality. Its replacement is in VA points, so the saved "
        "value cannot carry over."),
}


def retired_note(key: str, value) -> str:
    """What happened to a retired setting, for the analyst."""
    label, version, new, what = RETIRED[key]
    return (f"{label} = {value!r}: replaced in {version} by "
            f"{BY_KEY[new].label}. {what}")


def _mod(name):
    import importlib
    return importlib.import_module(f'.{name}', package=__package__)


def get(key):
    """Current value, read from the module that owns it."""
    s = BY_KEY[key]
    m = _mod(s.module)
    if s.module == 'filters':
        # The filter settings live inside a dict rather than as attributes.
        d = getattr(m, 'DEFAULT_FILTER_SETTINGS')
        return d.get({'filter_lp': 'lp', 'filter_hp': 'hp',
                      'filter_order': 'bp_ord'}[s.key], s.default)
    return getattr(m, s.attr, s.default)


def set_value(key, value):
    """Write a value back into the owning module."""
    s = BY_KEY[key]
    if s.kind == 'bool':
        value = bool(value)
    elif s.kind == 'int':
        value = int(value)
    elif s.kind == 'str':
        value = str(value).strip()
    else:
        value = float(value)
    if s.kind in ('int', 'float'):
        if s.lo is not None:
            value = max(s.lo, value)
        if s.hi is not None:
            value = min(s.hi, value)

    m = _mod(s.module)
    if s.module == 'filters':
        d = getattr(m, 'DEFAULT_FILTER_SETTINGS')
        d[{'filter_lp': 'lp', 'filter_hp': 'hp',
           'filter_order': 'bp_ord'}[s.key]] = value
    else:
        setattr(m, s.attr, value)

    return value


def as_dict():
    return {s.key: get(s.key) for s in SETTINGS}


def changed_from_default():
    return {k: v for k, v in as_dict().items()
            if v != BY_KEY[k].default}


def config_path(derivatives_root: str = "") -> str:
    base = derivatives_root or os.path.expanduser("~")
    return os.path.join(base, CONFIG_NAME)


def _tool_version():
    from .version import TOOL_VERSION
    return TOOL_VERSION


class SettingsError(Exception):
    """A settings file that cannot be written or read."""


def save(derivatives_root: str = "") -> str:
    """Write the current settings beside the study. Raises SettingsError:
    a save that fails quietly leaves the next session on other values."""
    p = config_path(derivatives_root)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"saved_at": datetime.now().isoformat(timespec="seconds"),
                       "settings": as_dict()}, fh, indent=2)
        os.replace(tmp, p)
    except OSError as exc:
        raise SettingsError(f"could not save settings to {p}: {exc}") from exc
    return p


def load(derivatives_root: str = ""):
    """Apply the settings saved for a study.

    Returns None when there is no settings file, else (applied, problems,
    retired): the non-default values now in force; the saved entries that
    could not be applied (a value out of range, or a setting this version
    does not know), each as text; and the settings an earlier version had,
    each with what replaced it (retired_note), which need no action. An
    unreadable file raises SettingsError rather than leaving the analysis on
    defaults without a word.
    """
    p = config_path(derivatives_root)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise SettingsError(f"could not read {p}: {exc}") from exc
    problems, retired = [], []
    for k, v in (data.get("settings") or {}).items():
        if k in RETIRED and k not in BY_KEY:
            retired.append(retired_note(k, v))
            continue
        if k not in BY_KEY:
            problems.append(f"{k}: not a setting in this version (ignored)")
            continue
        try:
            set_value(k, v)
        except Exception as exc:
            problems.append(f"{BY_KEY[k].label}: {v!r} not applied ({exc}); "
                            f"using {get(k)!r}")
    return changed_from_default(), problems, retired


def provenance_text() -> str:
    """The analysis-affecting settings, for the definitions file.

    Written out every time so the value actually used is recoverable from
    the outputs alone, without this application or this conversation.
    """
    lines = [
        "",
        "─" * 72,
        "ANALYSIS SETTINGS USED FOR THIS EXPORT  (Twitch Torque Analyser "
        f"v{_tool_version()})",
        "─" * 72,
        "",
        "These change which trials are included and how the metrics are",
        "computed. Recorded here so the values used travel with the data.",
        "",
    ]
    for s in SETTINGS:
        if not s.affects_analysis:
            continue
        v = get(s.key)
        mark = "" if v == s.default else f"   [CHANGED from default {s.default}]"
        lines.append(f"  {s.label:<46} {v}{mark}")
    lines.append("")
    return "\n".join(lines)
