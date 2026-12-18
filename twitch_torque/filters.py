"""
twitch_torque.filters
~~~~~~~~~~~~~~~~~~~~~
One place that turns filter settings into a filter function.

Used by the app, the inspector's live re-filter, the filter-preview dialog
and the headless re-run, so all four apply exactly the same filter.

The default is a 50 Hz low-pass, which is what the preview dialog has always
opened with. Twitch torque is a mechanical signal an order of magnitude
slower than that, so everything above it is transducer and mains noise. It is
applied by default rather than offered, because leaving it off is not a
neutral choice: an unfiltered trace makes peak detection noisier and the
analyst has no reason to want that.
"""

from __future__ import annotations

#: Applied to every file unless the analyst changes it.
DEFAULT_FILTER_SETTINGS = {
    "hp": 0.0,        # no high-pass: torque has real DC content
    "lp": 50.0,       # low-pass, Hz
    "bp_ord": 2,      # Butterworth order
    "notch": False,   # mains notch off; the low-pass already removes 50 Hz
    "nf": 50.0,
    "nq": 30.0,
}


def describe(settings) -> str:
    """Short human-readable summary, for the status label."""
    if not settings:
        return "none"
    bits = []
    hp = float(settings.get("hp", 0) or 0)
    lp = float(settings.get("lp", 0) or 0)
    if hp > 0:
        bits.append(f"HP {hp:g} Hz")
    if lp > 0:
        bits.append(f"LP {lp:g} Hz")
    if hp > 0 or lp > 0:
        bits.append(f"order {int(settings.get('bp_ord', 2) or 2)}")
    if settings.get("notch"):
        bits.append(f"notch {float(settings.get('nf', 50) or 50):g} Hz "
                    f"Q{float(settings.get('nq', 30) or 30):g}")
    return ", ".join(bits) if bits else "none"


class FilterSettingsError(ValueError):
    """The settings describe a filter that cannot be built at this rate."""


def _num(settings, key, default):
    v = settings.get(key, default)
    return default if v is None or v == "" else v


def design(settings, fs) -> list:
    """The (b, a) stages for *settings* at *fs*, in the order applied.

    Empty when nothing is switched on. Raises FilterSettingsError for
    settings that cannot be honoured, instead of quietly building a
    different filter (a high-pass at or above the low-pass used to become a
    high-pass only; a low-pass at or above Nyquist used to be skipped).
    """
    if not settings:
        return []
    if not fs or float(fs) <= 0:
        raise FilterSettingsError("sampling rate unknown")
    from scipy.signal import butter, iirnotch

    nyq = float(fs) / 2.0
    hp = float(_num(settings, "hp", 0))
    lp = float(_num(settings, "lp", 0))
    order = int(_num(settings, "bp_ord", 2))
    notch = bool(settings.get("notch", False))
    nf = float(_num(settings, "nf", 50))
    nq = float(_num(settings, "nq", 30))

    if hp < 0 or lp < 0:
        raise FilterSettingsError("cutoffs cannot be negative")
    if (hp > 0 or lp > 0) and order < 1:
        raise FilterSettingsError(f"filter order must be at least 1 (got {order})")
    for name, f in (("high-pass", hp), ("low-pass", lp)):
        if f >= nyq:
            raise FilterSettingsError(
                f"{name} {f:g} Hz is at or above Nyquist ({nyq:g} Hz)")
    if hp > 0 and lp > 0 and hp >= lp:
        raise FilterSettingsError(
            f"high-pass {hp:g} Hz must be below low-pass {lp:g} Hz")

    ba = []
    if hp > 0 and lp > 0:
        ba.append(butter(order, [hp / nyq, lp / nyq], btype="band"))
    elif hp > 0:
        ba.append(butter(order, hp / nyq, btype="high"))
    elif lp > 0:
        ba.append(butter(order, lp / nyq, btype="low"))
    if notch:
        if not 0 < nf < nyq:
            raise FilterSettingsError(
                f"notch {nf:g} Hz must be between 0 and Nyquist ({nyq:g} Hz)")
        if nq <= 0:
            raise FilterSettingsError(f"notch Q must be positive (got {nq:g})")
        ba.append(iirnotch(nf / nyq, nq))
    return ba


def build_filter_fn(settings, fs):
    """Return a zero-phase callable y -> y_filtered, or None if no filter is
    switched on. Raises FilterSettingsError for settings that cannot be built.

    Needs *fs* because every cutoff is relative to Nyquist, so the function
    cannot exist until a file is open.
    """
    ba = design(settings, fs)
    if not ba:
        return None
    from scipy.signal import filtfilt

    def _fn(y):
        out = y.copy()
        for b, a in ba:
            out = filtfilt(b, a, out)
        return out

    return _fn
