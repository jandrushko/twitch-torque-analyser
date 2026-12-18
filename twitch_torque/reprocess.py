"""
twitch_torque.reprocess
~~~~~~~~~~~~~~~~~~~~~~~
Deciding whether a previously analysed file can be re-run from its saved
session without asking the analyst anything.

Why this exists
---------------
A study analysed under an earlier version carries all of its manual work in
per-file session JSONs: twitch onset/offset marks, MVC onset/offset marks,
joint angles, invalid-trial flags and filter settings. What it does NOT carry
is the newer outputs -- the v2 VA columns, the plateau ratio, the corrected
VA. Re-running each file by hand restores nothing that is not already saved,
so the only real cost of doing it interactively is the analyst's time, one
dialogue at a time, across a few hundred files.

What it deliberately does NOT do
--------------------------------
Guess. A file whose session cannot be resolved is reported and left alone,
because the failure mode of guessing here is silent: an analysis that runs to
completion against the wrong channel produces numbers that look entirely
reasonable.

Difference from the MEP version
-------------------------------
mep_cmap records the analysed channel twice, as a name AND an index, and most
of its logic exists to arbitrate between them when they disagree. The twitch
session records the torque channel by NAME only, so that particular conflict
cannot arise and is not modelled. What can still go wrong is the channel
having been renamed or the file having moved, and both are handled.

Pure: no Tk, no disk reads of the recording itself, no exporter. A session
dict and a channel list in, a decision out, so the rules can be tested
against a handful of dictionaries rather than against a study.
"""

from __future__ import annotations
import os

#: The file can be re-run exactly as saved.
OK = "ok"
#: Re-runnable, but something about WHERE the recording lives had to be
#: corrected. Nothing about the analysis changes.
REPAIRED = "repaired"
#: The session cannot be re-run without asking the analyst something.
SKIP = "skip"


def resolve_source(session, json_dir, exists=os.path.isfile):
    """Find today's path for the recording a session was saved against.

    Returns ``(status, path, note)``.

    The session stores the source twice on purpose: ``source_file`` relative
    to the session JSON's own directory, and ``source_file_abs_hint`` as the
    absolute path on the machine that wrote it. The relative one is tried
    first, because that is the one that survives the whole study tree being
    moved or arriving on a different OneDrive mount point. The absolute hint
    is the fallback for the opposite case -- the JSON moved and the recording
    did not.

    *exists* is injected so the rules can be tested without a filesystem.
    """
    # Stored with "/" since 1.1.0, but accept "\\" too: a session written
    # on Windows must still resolve on macOS or Linux (a study shared
    # through cloud storage). Forward slashes work on Windows as well.
    rel = ((session or {}).get("source_file") or "").replace("\\", "/")
    hint = (session or {}).get("source_file_abs_hint") or ""

    if rel:
        cand = os.path.normpath(os.path.join(json_dir or "", rel))
        if exists(cand):
            return OK, cand, ""

    if hint and exists(hint):
        return (REPAIRED, os.path.normpath(hint),
                "resolved via absolute hint; the session JSON has moved "
                "relative to the recording")

    return SKIP, None, "recording not found at either saved location"


def resolve_channel(session, chan_list):
    """Check the saved torque channel is present in today's file.

    Returns ``(status, channel, note)``.

    A missing channel is SKIP rather than a guess. Picking "the only one that
    looks like torque" is exactly the silent failure this module exists to
    avoid: the run would complete and the numbers would look fine.
    """
    want = (session or {}).get("torque_channel") or ""
    names = list(chan_list or [])

    if not want:
        return SKIP, None, "session records no torque channel"
    if want in names:
        return OK, want, ""

    # A pure case-or-whitespace difference is a rename in presentation only,
    # not a different signal, so it is repaired rather than refused.
    norm = {str(n).strip().lower(): n for n in names}
    hit = norm.get(want.strip().lower())
    if hit is not None:
        return REPAIRED, hit, f"channel matched as {hit!r} (was {want!r})"

    return SKIP, None, (f"saved channel {want!r} is not in this file "
                        f"({len(names)} channel(s) present)")


def has_marks(session) -> bool:
    """True when the saved inspector state contains work worth re-running.

    A session with no onsets is not a partial analysis, it is a file that was
    opened and closed. Re-running it produces an all-NaN trials CSV, which
    is worse than leaving the entry alone: it looks like a result.
    """
    insp = (session or {}).get("inspector_session") or {}
    return bool(insp.get("onsets"))
