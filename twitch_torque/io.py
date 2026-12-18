"""
twitch_torque.io
~~~~~~~~~~~~~~~~
Spike2 file parsing — channel blocks, marker/event sources,
stimulus times, and sampling-rate detection.

Supported formats
-----------------
  Spike2 .txt export   — text file produced by Spike2's "Export to Text" menu
  Spike2 .smr (native) — binary Spike2 file read via Neo  (requires: pip install neo)

Uses a compiled Rust extension (spike2_parser) when available for ~9x
faster .txt file loading.  Falls back to pure Python automatically if
the extension is not installed — behaviour is identical either way.

Native .smr files are read directly; no channel-assignment step or sidecar
is needed (the torque channel is chosen in the app).

The parse_file() return value is always:
    channel_data   : ChannelData {channel_name: np.ndarray}, with
                     .fs[name] (Hz) and .t_start[name] (s) per channel
    marker_sources : list[str]  sorted unique marker/event source names
    fs             : float      sampling rate of the first channel (Hz);
                     use channel_data.fs[name] for a specific channel
    stim_data      : dict       {source: {code: [timestamps_in_seconds]}}
"""

from __future__ import annotations
import os
import re
from collections import OrderedDict
import numpy as np

from .spike2_smr import ChannelData

# ── Try to import the fast Rust extension (txt parser only) ──────────────────
# A source checkout contains a spike2_parser/ FOLDER (the Rust sources), which
# Python happily imports as an empty namespace package when the app is run
# from the project root. Only the compiled module has parse_file.
try:
    import spike2_parser as _spike2_rust
    _RUST_AVAILABLE = callable(getattr(_spike2_rust, "parse_file", None))
except ImportError:
    _RUST_AVAILABLE = False

# Marker row in a text export: time, then the code character and '???'.
_RE_STIM_ROW  = re.compile(r'^\s*([\d.]+)\s+"?(.)\?\?\?"?')


# ── Public API ────────────────────────────────────────────────────────────────

def is_smr(file_path: str) -> bool:
    """Return True if this file is a native Spike2 .smr binary."""
    return os.path.splitext(file_path)[1].lower() == '.smr'


def parse_file(path_or_lines) -> tuple:
    """
    Parse a Spike2 data file.

    Accepts a file path (.smr or .txt), or a pre-read list of .txt lines.
    Returns (channel_data, marker_sources, fs, stim_data); see the module
    docstring.
    """
    if isinstance(path_or_lines, str) and is_smr(path_or_lines):
        from .spike2_smr import read_smr
        return read_smr(path_or_lines)

    if _RUST_AVAILABLE and isinstance(path_or_lines, str):
        ch, srcs, fs, stim = _spike2_rust.parse_file(path_or_lines)
        return _with_meta(ch, fs), list(srcs), int(fs), dict(stim)

    return _parse_file_python(path_or_lines)


def _with_meta(channels, fs) -> ChannelData:
    """A Spike2 text export has one sampling rate and a common start."""
    out = ChannelData(channels)
    for name in out:
        out.fs[name] = float(fs)
        out.t_start[name] = 0.0
    return out


# ── Pure-Python .txt parser ───────────────────────────────────────────────────

def _samples(data_lines, start, name, first_line_no) -> np.ndarray:
    """Every whitespace-separated number from data_lines[start:], converted
    with float() so each value is exact. A token that is not a number raises
    ValueError naming its line (np.fromstring, used before, stopped there
    silently and returned a shortened channel). The Rust reader does the
    same, token for token."""
    out = []
    for li, dl in enumerate(data_lines[start:]):
        for t in dl.split():
            try:
                if '_' in t:            # float() allows 1_000; Rust does not
                    raise ValueError
                out.append(float(t))
            except ValueError:
                raise ValueError(
                    f"Channel '{name}', line {first_line_no + start + li}: "
                    f"'{t}' is not a number.") from None
    return np.array(out, dtype=np.float64)


def _parse_file_python(path_or_lines) -> tuple[OrderedDict, list[str], int, dict]:
    """Pure-Python fallback parser for Spike2 .txt exports."""
    # ── Obtain lines ─────────────────────────────────────────────────────────
    if isinstance(path_or_lines, str):
        with open(path_or_lines, 'rb') as fh:
            raw = fh.read()
        text = raw.decode('latin-1', errors='replace').replace('\r\n', '\n').replace('\r', '\n')
        lines_list = text.split('\n')
    else:
        lines_list = [l.replace('\r\n', '\n').replace('\r', '\n').rstrip('\n')
                      for l in path_or_lines]

    def _clean(s: str) -> str:
        s = s.strip()
        if s.startswith('"') and s.endswith('"') and len(s) >= 2:
            s = s[1:-1]
        return s.strip()

    def _tab_fields(line: str) -> list:
        return [_clean(f) for f in line.split('\t')]

    channels:       OrderedDict = OrderedDict()
    marker_sources: list        = []
    stim_data:      dict        = {}
    fs:             int         = 0

    n = len(lines_list)

    # ── Sample rate from SUMMARY block ───────────────────────────────────────
    in_summary = False
    for line in lines_list:
        t = _clean(line)
        if t.upper() == 'SUMMARY':
            in_summary = True
            continue
        if in_summary:
            if not t:
                continue
            first_f = _clean(line.split('\t')[0])
            if first_f.upper() in ('CHANNEL', 'INFORMATION'):
                break
            fields = _tab_fields(line)
            if len(fields) >= 4 and fields[1].lower() == 'waveform':
                try:
                    fs = int(float(fields[3]))
                    break
                except (ValueError, OverflowError):
                    pass

    # ── Parse CHANNEL blocks ──────────────────────────────────────────────────
    i = 0
    while i < n:
        first_field = _clean(lines_list[i].split('\t')[0])
        if first_field.upper() != 'CHANNEL':
            i += 1
            continue

        j = i + 1
        while j < n and not _clean(lines_list[j]):
            j += 1
        if j >= n:
            break
        block_type = _clean(lines_list[j]).lower()

        k = j + 1
        while k < n and not _clean(lines_list[k]):
            k += 1
        if k >= n:
            break
        block_name = _clean(lines_list[k])

        block_end = n
        for m in range(k + 1, n):
            if _clean(lines_list[m].split('\t')[0]).upper() == 'CHANNEL':
                block_end = m
                break

        data_lines = lines_list[k + 1:block_end]

        is_wave   = block_type == 'waveform'
        is_marker = block_type in ('marker', 'evt+', 'event')

        if is_wave:
            sample_start_idx = None
            fs_local = fs
            for li, dl in enumerate(data_lines):
                first_dl = _clean(dl.split('\t')[0])
                if first_dl.upper() == 'START':
                    sample_start_idx = li + 1
                    sf = _tab_fields(dl)
                    if len(sf) >= 3 and fs_local == 0:
                        try:
                            iv = float(sf[2])
                            if iv > 0:
                                fs_local = int(round(1.0 / iv))
                        except (ValueError, OverflowError, ZeroDivisionError):
                            pass
                    break
                if fs_local == 0:
                    sf = _tab_fields(dl)
                    if len(sf) >= 2:
                        try:
                            f = float(sf[1])
                            if f > 100:
                                fs_local = int(f)
                        except (ValueError, OverflowError):
                            pass

            if fs == 0 and fs_local > 0:
                fs = fs_local

            if sample_start_idx is not None:
                arr = _samples(data_lines, sample_start_idx, block_name, k + 2)
                if len(arr) > 0:
                    channels[block_name] = arr

        elif is_marker:
            if block_name not in marker_sources:
                marker_sources.append(block_name)
            src_stim: dict = {}
            for dl in data_lines:
                m2 = _RE_STIM_ROW.match(dl.strip())
                if m2:
                    code = m2.group(2)
                    src_stim.setdefault(code, []).append(float(m2.group(1)))
            stim_data[block_name] = src_stim

        i = block_end

    if not channels:
        raise ValueError(
            "No Waveform channel data found — check Spike2 export format.")

    return _with_meta(channels, fs), sorted(marker_sources), fs, stim_data
