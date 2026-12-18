"""
twitch_torque.angles
~~~~~~~~~~~~~~~~~~~~
Joint position at each stimulus, read from a position channel (an
isokinetic dynamometer's position output, a goniometer), and grouped so
trials at different joint angles are not averaged together.

Joint angle used to be typed per trial. A trial left at the default label
then joined the wrong group: in one development-dataset file, two resting twitches recorded
at the 30 deg position (and one mid-repositioning) were labelled 80 deg and
averaged with the 80 deg trials; the label also chooses which MVCs the
submaximal check compares.

Positions are grouped by the gaps between them, in the channel's own units:
there is no calibration from volts to degrees, and none is needed to tell
positions apart. Naming a group ("30deg") stays the analyst's decision,
made once per group rather than once per trial.
"""

from __future__ import annotations
import re
import numpy as np

#: Channel names taken to be a joint position, case-insensitive.
POSITION_NAME = re.compile(r"pos|angle|gonio|joint", re.IGNORECASE)

#: The position before each stimulus is the median over this window.
POSITION_WINDOW_S = 0.5

#: Two stimuli are at different positions when the gap between their
#: positions is more than this fraction of the whole spread of positions in
#: the file, and more than POSITION_NOISE_MULT x the typical jitter of the
#: position within a window. In the development dataset positions within a group
#: spread by <= 1 V and groups are ~14 V apart.
GAP_FRACTION = 0.15
POSITION_NOISE_MULT = 10.0


def find_position_channel(names, exclude=()):
    """The first channel whose name looks like a joint position, or None."""
    for n in names:
        if n not in exclude and POSITION_NAME.search(str(n)):
            return n
    return None


def positions_at(pos, fs, t0, stim_times, window_s=POSITION_WINDOW_S):
    """(position, jitter) before each stimulus.

    *stim_times* and *t0* (the channel's start) are on the event clock.
    Position is the median of the window, jitter its max - min: a joint
    that was moving at the stimulus (isokinetic) shows as a large jitter.
    NaN where the window is outside the recording.
    """
    pos = np.asarray(pos, dtype=float)
    n = max(1, int(round(window_s * fs)))
    val = np.full(len(stim_times), np.nan)
    jit = np.full(len(stim_times), np.nan)
    for k, t in enumerate(stim_times):
        i1 = int(round((float(t) - t0) * fs))
        i0 = i1 - n
        if i0 < 0 or i1 > pos.size or i1 <= i0:
            continue
        w = pos[i0:i1]
        val[k] = float(np.median(w))
        jit[k] = float(w.max() - w.min())
    return val, jit


def group_positions(values, jitter=None):
    """Group stimulus positions. Returns a list of groups, ordered by
    position, each a dict with ``members`` (indices into *values*),
    ``center`` (median), ``lo`` and ``hi``. NaN positions are left out.
    """
    v = np.asarray(values, dtype=float)
    idx = np.flatnonzero(np.isfinite(v))
    if idx.size == 0:
        return []
    order = idx[np.argsort(v[idx])]
    sv = v[order]
    span = float(sv[-1] - sv[0])
    noise = 0.0
    if jitter is not None:
        j = np.asarray(jitter, dtype=float)[idx]
        j = j[np.isfinite(j)]
        noise = float(np.median(j)) if j.size else 0.0
    min_gap = max(GAP_FRACTION * span, POSITION_NOISE_MULT * noise)
    cuts = np.flatnonzero(np.diff(sv) > min_gap) + 1 if span > 0 else []
    groups = []
    for part in np.split(np.arange(sv.size), cuts):
        mem = order[part]
        vals = v[mem]
        groups.append(dict(members=sorted(int(m) for m in mem),
                           center=float(np.median(vals)),
                           lo=float(vals.min()), hi=float(vals.max())))
    return groups


def suggest_labels(groups, current_labels, default=None):
    """A starting name for each group: the label most of its trials already
    carry. In a file where every trial still has *default* (nobody has
    labelled it) the default says nothing and is ignored; once any trial
    has another label, the default is a real choice too. None where there
    is nothing to go on. Two groups never get the same suggestion: the
    larger group keeps it."""
    out = [None] * len(groups)
    taken = {}
    every = [current_labels.get(m) for g in groups for m in g["members"]]
    untouched = all(l == default for l in every)
    for g_i, g in enumerate(groups):
        labs = [current_labels.get(m) for m in g["members"]]
        labs = [l for l in labs if l and not (untouched and l == default)]
        if not labs:
            continue
        best = max(set(labs), key=labs.count)
        prev = taken.get(best)
        if prev is None or len(groups[prev]["members"]) < len(g["members"]):
            if prev is not None:
                out[prev] = None
            out[g_i] = best
            taken[best] = g_i
    return out


def disagreements(groups, labels):
    """Trials whose label differs from the label most of their group has.
    Returns [(trial index, its label, the group's label)]."""
    out = []
    for g in groups:
        labs = [labels.get(m) for m in g["members"]]
        known = [l for l in labs if l]
        if not known:
            continue
        major = max(set(known), key=known.count)
        for m, l in zip(g["members"], labs):
            if l != major:
                out.append((m, l, major))
    return out
