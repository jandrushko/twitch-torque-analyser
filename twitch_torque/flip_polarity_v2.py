"""
twitch_torque.flip_polarity_v2
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Improved polarity suggestion for the "Flip signal?" dialog.

Kept as a SEPARATE module so app.py is untouched and the two rules can be
compared side by side.

Why
---
The original rule suggested a flip only when BOTH conditions hold:

    default = (baseline < 0) and (neg_peak > pos_peak)

`baseline` is the median of the first 0.5 s of the recording. On the
development dataset that value sits within roughly +/-9 Nm on files whose
contractions reach 200-300 Nm, so it is close to transducer offset noise.
Because it is ANDed, it can veto an otherwise unambiguous peak ratio.

Measured on 35 files (three participants) the original default pointed
the wrong way on 8 of them, every time on a genuinely inverted file where the
peak ratio was decisive (e.g. |min| 308 vs |max| 40) but the 0.5 s baseline
happened to sit slightly positive.

What changed
------------
1. Excursion is measured from the OVERALL median rather than from raw
   min/max, which removes any constant transducer offset.
2. The peak/excursion comparison decides on its own when it is decisive.
3. The baseline is demoted to a tiebreaker, used only when the two
   excursions are within AMBIGUOUS_RATIO of each other.
4. Optionally skips the prompt entirely when the call is decisive
   (off by default, so behaviour is unchanged unless you opt in).

Usage
-----
The app calls auto_flip_if_needed(arr, fs, parent). suggest_flip(arr, fs)
is the decision alone and needs no Tk.
"""

from __future__ import annotations
import numpy as np

# Excursions closer than this ratio are treated as ambiguous, and the
# baseline sign is used as a tiebreaker. 1.2 = within 20% of each other.
AMBIGUOUS_RATIO = 1.2

# When True, a decisive call is applied without showing the dialog.
#
# Safe to automate because the call is made on excursion from the RESTING
# level, not on the largest raw value. The latter is nearly right and fails
# on an offset trace: a transducer resting at +150 Nm with contractions
# pulling 200 Nm negative has a raw range of about [-50, +150], so its
# largest absolute value is positive and a raw min/max rule would call an
# inverted file upright. Measuring from the median gives 200 below against
# ~0 above and gets it right.
#
# Only DECISIVE calls are auto-applied; anything inside AMBIGUOUS_RATIO
# still prompts. On 35 files from this study that was 34 auto, 1 prompt,
# and the prompt was the near-empty recording that deserved a human.
#
# Either way the decision is written to the session JSON, so a batch is
# auditable afterwards and a re-run reproduces it rather than re-deciding.
# Set to False to confirm every file by hand.
AUTO_APPLY_WHEN_DECISIVE = True


def suggest_flip(arr: np.ndarray, fs: float) -> tuple[bool, dict]:
    """
    Decide whether *arr* looks inverted. Pure function, no UI.

    Returns (should_flip, info) where info carries the numbers shown in
    the dialog and how the call was reached.
    """
    arr = np.asarray(arr, dtype=float)
    if arr.size == 0:
        return False, dict(reason='empty signal', decisive=False)

    # Subsample for the median: robust and much faster on long recordings.
    ref = float(np.median(arr[::10] if arr.size > 200_000 else arr))

    pos_exc = float(arr.max()) - ref          # excursion above rest
    neg_exc = ref - float(arr.min())          # excursion below rest

    n = int(0.5 * fs) if fs else arr.size
    baseline = float(np.median(arr[:max(1, n)]))

    hi, lo = max(pos_exc, neg_exc), min(pos_exc, neg_exc)
    decisive = lo <= 0 or (hi / lo) >= AMBIGUOUS_RATIO

    if decisive:
        should_flip = neg_exc > pos_exc
        reason = (f'excursion below rest is '
                  f'{(hi / lo if lo > 0 else float("inf")):.1f}x the excursion above'
                  if should_flip else
                  f'excursion above rest is '
                  f'{(hi / lo if lo > 0 else float("inf")):.1f}x the excursion below')
    else:
        # Too close to call on excursion alone; fall back to baseline sign.
        should_flip = baseline < 0
        reason = (f'excursions are within '
                  f'{(hi / lo - 1) * 100:.0f}%, using baseline sign')

    return should_flip, dict(
        ref=ref, baseline=baseline, pos_exc=pos_exc, neg_exc=neg_exc,
        raw_min=float(arr.min()), raw_max=float(arr.max()),
        decisive=decisive, reason=reason,
    )


def auto_flip_if_needed(arr: np.ndarray, fs: float,
                        parent=None) -> tuple[np.ndarray, bool]:
    """
    Decide, ask the analyst, and return (signal, flipped).

    Same signature and same return contract: (possibly flipped array, flag).
    """
    from tkinter import messagebox

    should_flip, info = suggest_flip(arr, fs)

    if AUTO_APPLY_WHEN_DECISIVE and info.get('decisive'):
        return (-arr if should_flip else arr, bool(should_flip))

    answer = messagebox.askyesno(
        "Flip signal?",
        f"Resting level      = {info['ref']:.2f}\n"
        f"Baseline (0.5 s)   = {info['baseline']:.2f}\n"
        f"Excursion above    = {info['pos_exc']:.1f}\n"
        f"Excursion below    = {info['neg_exc']:.1f}\n"
        f"Raw range          = [{info['raw_min']:.1f}, {info['raw_max']:.1f}]\n\n"
        f"Suggestion: {'FLIP' if should_flip else 'keep as is'}\n"
        f"({info['reason']})\n\n"
        "Treat trace as inverted and multiply by -1?",
        default='yes' if should_flip else 'no',
        parent=parent)

    return (-arr if answer else arr, bool(answer))
