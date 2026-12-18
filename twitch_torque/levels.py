"""
twitch_torque.levels
~~~~~~~~~~~~~~~~~~~~
Torque levels measured relative to the recording itself, so the same rules
work for any muscle, dynamometer and offset.

The inspector used fixed values in Nm: "on a contraction" meant more than
20 Nm before the stimulus, and the twitch detectors' noise floor was
0.5 Nm. On a hand muscle whose maximal contraction is 10 Nm no stimulus
would ever count as on a contraction, and 0.5 Nm is half its twitch; on a
dynamometer that rests at +25 Nm under the limb's weight, every stimulus
would.

Here a level is measured from the LOCAL resting level (the quietest
200 ms within LOCAL_REST_HALF_S of the stimulus, so a slow drift or a
change in passive torque between joint angles is followed) and compared
with the recording's range (local rest to the 99.9th percentile).

These only choose the inspector's starting view and its provisional marks.
No exported number depends on them: whether a trial is superimposed comes
from the analyst's MVC marks.
"""

from __future__ import annotations
import numpy as np

#: A stimulus is on a contraction when the torque in the PRE_STIM_S before
#: it is more than this fraction of the recording's range above local rest.
#: Chosen to miss no contraction: on 311 stimuli in the development dataset (105 on an
#: MVC) the smallest contraction was 0.111 of range; 11 resting stimuli on
#: elevated passive torque were also above 0.10 and open in the MVC view,
#: which the analyst can see and toggle. Missing a contraction is worse:
#: the resting-twitch detector would then place marks on the plateau.
CONTRACTION_FRACTION = 0.10

#: Noise floor for the twitch detectors, as a fraction of the range. About
#: 0.5 Nm on a 200 Nm range, which is what the fixed floor was.
NOISE_FLOOR_FRACTION = 0.0025

PRE_STIM_S = 0.5
LOCAL_REST_HALF_S = 15.0
REST_WINDOW_S = 0.2
_REST_PERCENTILE = 2


class SignalLevels:
    """Rest and range for one signal. Build once per signal; cheap to query."""

    def __init__(self, sig, fs):
        self.sig = np.asarray(sig, dtype=float)
        self.fs = float(fs)
        n = self.sig.size
        k = max(1, int(REST_WINDOW_S * self.fs))
        if n >= k:
            c = np.concatenate(([0.0], np.cumsum(self.sig)))
            self._mm = (c[k:] - c[:-k]) / k          # moving mean, length n-k+1
        else:
            self._mm = np.array([self.sig.mean()]) if n else np.array([0.0])
        self._k = k
        self.top = float(np.percentile(self.sig, 99.9)) if n else 0.0

    def local_rest(self, i_s: int) -> float:
        h = int(LOCAL_REST_HALF_S * self.fs)
        lo = max(0, i_s - h)
        hi = min(self._mm.size, max(lo + 1, i_s + h - self._k + 1))
        step = max(1, int(0.002 * self.fs))
        return float(np.percentile(self._mm[lo:hi:step], _REST_PERCENTILE))

    def range(self, i_s: int) -> float:
        return max(self.top - self.local_rest(i_s), 0.0)

    def above_rest(self, i_s: int, window_s: float = PRE_STIM_S) -> float:
        """Mean torque in the window before sample i_s, above local rest."""
        a = max(0, i_s - int(window_s * self.fs))
        if i_s <= a:
            return 0.0
        return float(self.sig[a:i_s].mean()) - self.local_rest(i_s)

    def on_contraction(self, i_s: int) -> bool:
        r = self.range(i_s)
        return r > 0 and self.above_rest(i_s) > CONTRACTION_FRACTION * r

    def noise_floor(self, i_s: int) -> float:
        return NOISE_FLOOR_FRACTION * self.range(i_s)
