"""
Output layout: 'beh' folder, recording-led filenames, and the five places
that must agree about them.

Run:  python test_naming.py
"""
import os, shutil, tempfile
import numpy as np

from twitch_torque import naming as NM
from twitch_torque import exporter_va_v2 as E
from twitch_torque import results_summary as RS
from twitch_torque import reprocess_runner as rr
from twitch_torque.exporter_va_v2 import EXT_COLUMN_ORDER

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


REC = os.path.join(os.sep, 'raw', 'sub-002', 'ses-3', 'sub-002_ses-3_limb-right_250509.smr')

# ── Names lead with the recording, tool tag before the role ──────────────
check('trials name', NM.trials_csv(REC),
      'sub-002_ses-3_limb-right_250509_twitch_torque_trials.csv')
check('session name', NM.session_json(REC),
      'sub-002_ses-3_limb-right_250509_twitch_torque_session.json')
check('base name', NM.base_name(REC),
      'sub-002_ses-3_limb-right_250509_twitch_torque')
check('no leading tool tag', NM.trials_csv(REC).startswith('twitch_torque'),
      False)

# ── Recognisers accept new AND legacy ────────────────────────────────────
check('new trials recognised', NM.is_trials_csv(NM.trials_csv(REC)), True)
check('legacy trials recognised',
      NM.is_trials_csv('twitch_torque_sub-002_ses-3_trials.csv'), True)
check('new session recognised', NM.is_session_json(NM.session_json(REC)), True)
check('legacy session recognised',
      NM.is_session_json('twitch_torque_sub-002_session.json'), True)
check('unrelated CSV ignored', NM.is_trials_csv('mep_cmap_trials.csv'), False)
check('a summary is not a trials file',
      NM.is_trials_csv(NM.base_name(REC) + '_summary.csv'), False)
check('full paths work too',
      NM.is_trials_csv(os.path.join('a', 'b', NM.trials_csv(REC))), True)

# ── Output directory is beh inside the session folder ────────────────────
tmp = tempfile.mkdtemp(prefix='tt_naming_')
try:
    d = NM.output_dir(os.path.join(tmp, 'derivatives'),
                      os.path.join('sub-002', 'ses-3'))
    check('beh folder created', os.path.isdir(d), True)
    tail = d.replace(tmp + os.sep, '')
    check('layout', tail,
          os.path.join('derivatives', 'sub-002', 'ses-3', 'beh'))
    check('derivatives not doubled',
          NM.output_dir(os.path.join(tmp, 'derivatives'), 'sub-002'),
          os.path.join(tmp, 'derivatives', 'sub-002', 'beh'))
    check('derivatives appended when missing',
          NM.output_dir(tmp, 'sub-002'),
          os.path.join(tmp, 'derivatives', 'sub-002', 'beh'))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# ── End to end: a real export lands where it should ──────────────────────
FS, N = 1000.0, int(1000.0 * 30)
tmp = tempfile.mkdtemp(prefix='tt_naming2_')
try:
    sig = np.zeros(N)
    i0, i1, r = int(5 * FS), int(12 * FS), int(0.5 * FS)
    sig[i0:i0 + r] += np.linspace(0, 100, r)
    sig[i0 + r:i1 - r] += 100
    sig[i1 - r:i1] += np.linspace(100, 0, r)

    def tw(amp, tau=0.05):
        tt = np.arange(0, int(0.6 * FS)) / FS
        return amp * (tt / tau) * np.exp(1 - tt / tau)

    for t0, amp in ((8.5, 5.0), (17.0, 25.0)):
        k = int((t0 + 0.02) * FS)
        w = tw(amp)
        sig[k:k + len(w)] += w

    rec_path = os.path.join(tmp, 'sub-002_ses-3_limb-right_250509.smr')
    rep = rr.SessionReplay(sig, FS, [8.5, 17.0], ['F', 'F'], rec_path)
    rep.onsets = {0: 8.52, 1: 17.02}
    rep.offsets = {0: 9.00, 1: 17.50}
    rep.mvc_onsets = {0: 5.0}
    rep.mvc_offsets = {0: 12.0}
    rep.joint_angles = {0: '80deg'}
    rep.compute_metrics()

    deriv = os.path.join(tmp, 'derivatives')
    out = E.write_outputs(rep, deriv,
                          sub_label=os.path.join('sub-002', 'ses-3'),
                          save_pngs=False)

    rel = out['csv_file'].replace(deriv + os.sep, '')
    check('CSV path', rel, os.path.join(
        'sub-002', 'ses-3', 'beh',
        'sub-002_ses-3_limb-right_250509_twitch_torque_trials.csv'))

    # The results summary must still find it.
    s = RS.scan(deriv, EXT_COLUMN_ORDER)
    check('results summary finds it', s['n_files'], 1)

    # Stage 2's recogniser must too.
    check('stage2 recogniser agrees',
          NM.is_trials_csv(os.path.basename(out['csv_file'])), True)

    # Study-level files stay at the derivatives root, not in beh.
    check('definitions at root',
          os.path.dirname(out['defs_file']), deriv)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print('ALL CHECKS PASSED' if not fails
      else 'FAILURES:\n  ' + '\n  '.join(fails))

if fails and __name__ == '__main__':
    raise SystemExit(1)
