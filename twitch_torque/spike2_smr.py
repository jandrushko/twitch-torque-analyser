"""
twitch_torque.spike2_smr
~~~~~~~~~~~~~~~~~~~~~~~~
Native Spike2 .smr reader (via Neo).

Returns every analogue channel with its own sampling rate and start time,
and every event/marker channel's events grouped by marker code, so the rest
of the tool never has to assume that channels share a rate or a start.

Time origin: event times and channel start times are both expressed
relative to the start of the FIRST analogue channel. Spike2 samples its
channels in turn, so later channels start a fraction of a sample after it
(25 µs per channel at 5 kHz with six channels); ChannelData.t_start carries
that offset so time differences between a channel and an event can be
exact.

Marker codes are decoded as Spike2's own text export does: DigMark events
are split by code letter (A, B, C...).

This reader deliberately ignores <file>.smr_config.json. That sidecar
belongs to MEP-CMAP Analyser, where it names the EMG channel; reading it
here would let one tool's channel choice silently change the other's.
"""

from __future__ import annotations

import os
import threading
import logging
from collections import OrderedDict

import numpy as np


class ChannelData(OrderedDict):
    """{channel name: samples}, plus per-channel metadata.

    fs[name]      sampling rate (Hz)
    t_start[name] start time (s) relative to the event-time origin
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fs: dict = {}
        self.t_start: dict = {}

    def rate(self, name, default=None):
        """Sampling rate of *name*; channels in one .smr can differ."""
        return float(self.fs.get(name, default))

    def start(self, name):
        """Start time of *name* (s) on the event clock."""
        return float(self.t_start.get(name, 0.0))

    def copy(self):
        out = ChannelData(self)
        out.fs = dict(self.fs)
        out.t_start = dict(self.t_start)
        return out


# ---------------------------------------------------------------------------
# Loading (one-file cache: the app parses, then may re-read the same file)
# ---------------------------------------------------------------------------

_cache_lock = threading.Lock()
_cache: dict = {"path": None, "mtime": None, "seg": None, "names": None}


def _b2s(x) -> str:
    return (x.decode("latin-1", errors="replace")
            if isinstance(x, (bytes, bytearray)) else str(x))


def _load(file_path: str):
    """Return (Neo segment, analogue channel names) for *file_path*."""
    mtime = os.path.getmtime(file_path)
    with _cache_lock:
        if _cache["path"] == file_path and _cache["mtime"] == mtime:
            return _cache["seg"], _cache["names"]

    try:
        import neo
    except ImportError:
        raise ImportError(
            "The 'neo' package is required to read native Spike2 .smr files.\n"
            "Install it with:  pip install neo")

    size = os.path.getsize(file_path)
    reader = neo.io.Spike2IO(filename=file_path, try_signal_grouping=False)
    try:
        reader.parse_header()
        names = [_b2s(m["name"]) for m in reader.header["signal_channels"]]
        # Neo logs (it does not warn) that units such as "Nm" are not known
        # to its units library, once per channel per read. The tool uses
        # the raw values and its own unit labels, so the message is noise.
        neo_log = logging.getLogger("Neo")
        neo_log.addFilter(_drop_unit_message)
        try:
            block = reader.read_block(lazy=False)
        finally:
            neo_log.removeFilter(_drop_unit_message)
    except TypeError as exc:
        # Neo fails this way on recordings that hold no data at all (seen on
        # 13 zero-length files in one study). Say so, rather than surfacing
        # an arithmetic error from inside Neo.
        raise ValueError(
            f"{os.path.basename(file_path)} contains no recorded data "
            f"({size:,} bytes); nothing to analyse.") from exc
    if not block.segments or not block.segments[0].analogsignals:
        raise ValueError(
            f"{os.path.basename(file_path)} contains no analogue channels.")
    seg = block.segments[0]
    if len(names) != len(seg.analogsignals):
        names = [s.name for s in seg.analogsignals]

    with _cache_lock:
        _cache.update(path=file_path, mtime=mtime, seg=seg, names=names)
    return seg, names


def _drop_unit_message(record) -> bool:
    return "can not be converted to a quantity" not in record.getMessage()


# ---------------------------------------------------------------------------
# Marker code decoding
# ---------------------------------------------------------------------------

def _decode_marker_code(raw) -> str:
    """One marker code as a printable string: 'A', 'B', ... or '?'."""
    s = _b2s(raw).strip()
    if s.isdigit():                      # e.g. "66" -> 'B'
        v = int(s)
        if 32 <= v <= 126:
            return chr(v)
    return s if s else "?"


def _event_codes(evt) -> list:
    """Per-event marker codes for a Neo Event/Epoch/SpikeTrain.

    1. evt.labels, when present and not all blank
    2. evt.waveforms (DigMark stores the code as the first sample)
    3. otherwise the channel name for every event
    """
    n = len(evt.times)
    labels = getattr(evt, "labels", None)
    if labels is not None and len(labels) == n:
        codes = [_decode_marker_code(lb) for lb in labels]
        if any(c not in ("", "?") for c in codes):
            return codes
    waves = getattr(evt, "waveforms", None)
    if waves is not None and len(waves) == n:
        try:
            out = []
            for w in waves:
                v = int(float(np.asarray(w).flat[0]))
                out.append(chr(v) if 32 <= v <= 126 else "?")
            return out
        except (TypeError, ValueError):
            pass
    return [evt.name] * n


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def read_smr(file_path: str):
    """Read a .smr file.

    Returns (channel_data, marker_sources, fs, stim_data):
      channel_data   ChannelData of every analogue channel
      marker_sources sorted names of event channels that have events
      fs             sampling rate of the first analogue channel (Hz);
                     use channel_data.fs[name] for a specific channel
      stim_data      {event channel: {code: [times, s]}}
    """
    seg, names = _load(file_path)
    t0 = float(seg.analogsignals[0].t_start.rescale("s").magnitude)

    channel_data = ChannelData()
    for name, sig in zip(names, seg.analogsignals):
        arr = np.asarray(sig.magnitude, dtype=float).ravel()
        if arr.size == 0:
            continue
        channel_data[name] = arr
        channel_data.fs[name] = float(sig.sampling_rate.rescale("Hz").magnitude)
        channel_data.t_start[name] = (
            float(sig.t_start.rescale("s").magnitude) - t0)
    if not channel_data:
        raise ValueError(
            f"No analogue channels could be read from "
            f"{os.path.basename(file_path)}.")

    stim_data: dict = {}
    for evt in list(seg.events) + list(seg.epochs) + list(seg.spiketrains):
        times = evt.times.rescale("s").magnitude - t0
        by_code: dict = {}
        for t, code in zip(times, _event_codes(evt)):
            if t >= 0:
                by_code.setdefault(code, []).append(float(t))
        if by_code:
            stim_data[evt.name] = by_code

    first = next(iter(channel_data))
    return channel_data, sorted(stim_data), channel_data.fs[first], stim_data
