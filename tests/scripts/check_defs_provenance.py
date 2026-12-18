"""
The definitions file is written once at the derivatives root, not once per
input file, and a mid-study settings change is still recoverable.

Run:  python test_defs_provenance.py
"""
import csv, json, os, tempfile, shutil
import numpy as np

from twitch_torque import exporter_va_v2 as E
from twitch_torque import settings as S
from twitch_torque import reprocess_runner as rr
from twitch_torque.metrics import calc_metrics

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


FS, N = 1000.0, int(1000.0 * 30)


def make_replay(path):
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

    rep = rr.SessionReplay(sig, FS, [8.5, 17.0], ['F', 'F'], path)
    rep.onsets = {0: 8.52, 1: 17.02}
    rep.offsets = {0: 9.00, 1: 17.50}
    rep.mvc_onsets = {0: 5.0}
    rep.mvc_offsets = {0: 12.0}
    rep.joint_angles = {0: '80deg'}
    rep.compute_metrics()
    return rep


tmp = tempfile.mkdtemp(prefix='tt_defs_')
deriv = os.path.join(tmp, 'derivatives')

try:
    # Three files, in two different sub folders, exported with the default
    # threshold; then a fourth after the threshold is changed.
    for i, sub in enumerate(('sub-001', 'sub-001', 'sub-002')):
        rep = make_replay(os.path.join(tmp, f'{sub}_run{i}.smr'))
        E.write_outputs(rep, deriv, sub_label=sub, save_pngs=False)

    S.set_value('plateau_min_ratio', 0.70)
    rep = make_replay(os.path.join(tmp, 'sub-002_run9.smr'))
    out = E.write_outputs(rep, deriv, sub_label='sub-002', save_pngs=False)

    # ── One definitions file, at the root ────────────────────────────────
    found = []
    for root, _d, files in os.walk(deriv):
        for f in files:
            if 'metric_definitions' in f:
                found.append(os.path.relpath(os.path.join(root, f), deriv))
    check('exactly one definitions file', len(found), 1)
    check('it lives at the derivatives root', found and os.sep not in found[0],
          True)
    check('named without a file stem', found and found[0],
          E.DEFS_FILENAME)
    check('write_outputs returns that path',
          os.path.basename(out['defs_file']), E.DEFS_FILENAME)

    # ── Trials CSVs still per file, in their sub folders ─────────────────
    csvs = [f for r, _d, fs in os.walk(deriv) for f in fs
            if f.endswith('_trials.csv')]
    check('four trials CSVs', len(csvs), 4)

    # ── Filenames lead with the recording, and sit in beh/ ───────────────
    # Outputs share a derivatives tree with other analyses of the same
    # recordings, so they go in a 'beh' folder and lead with the recording
    # name rather than the tool's.
    from twitch_torque import naming as NM
    check('no tool tag at the front',
          [f for f in csvs if f.startswith('twitch_torque')], [])
    for f in csvs:
        if not NM.is_trials_csv(f):
            fails.append(f'unrecognised CSV name: {f}')
        if not f.endswith('_twitch_torque_trials.csv'):
            fails.append(f'unexpected CSV suffix: {f}')
    beh = [os.path.basename(os.path.dirname(os.path.join(r, f)))
           for r, _d, fs in os.walk(deriv) for f in fs
           if f.endswith('_trials.csv')]
    check('every CSV is in a beh folder', set(beh), {'beh'})

    # ── The log records each export, and catches the change ──────────────
    log = os.path.join(deriv, E.PROVENANCE_LOG)
    check('export log exists', os.path.isfile(log), True)
    with open(log, newline='', encoding='utf-8-sig') as fh:
        rows = list(csv.DictReader(fh))
    check('one log row per export', len(rows), 4)
    ratios = [r['plateau_min_ratio'] for r in rows]
    check('first three used the default', ratios[:3], ['0.8', '0.8', '0.8'])
    check('the fourth recorded the change', ratios[3], '0.7')
    check('log names the CSV', rows[0]['trials_csv'].endswith('_trials.csv'),
          True)
    check('log records trial count', rows[0]['n_trials'], '2')

    # ── The shared file says it cannot speak for individual exports ──────
    with open(os.path.join(deriv, E.DEFS_FILENAME), encoding='utf-8') as fh:
        defs = fh.read()
    check('defs carries the current state', '0.7' in defs, True)
    check('defs points at the log', E.PROVENANCE_LOG in defs, True)
    check('defs still has the metric definitions', 'VA_percent' in defs, True)

    # ── Re-exporting replaces, rather than accumulating ──────────────────
    # Done last because it adds a log row. Two CSVs of the same trials in
    # one folder is what the old distinct prefix risked, and Stage 2 would
    # have counted both.
    before = len([f for r, _d, fs in os.walk(deriv) for f in fs
                  if f.endswith('_trials.csv')])
    E.write_outputs(make_replay(os.path.join(tmp, 'sub-001_run0.smr')),
                    deriv, sub_label='sub-001', save_pngs=False)
    after = len([f for r, _d, fs in os.walk(deriv) for f in fs
                 if f.endswith('_trials.csv')])
    check('re-export replaces rather than duplicates', after, before)

finally:
    S.set_value('plateau_min_ratio', 0.80)
    shutil.rmtree(tmp, ignore_errors=True)

print('ALL CHECKS PASSED' if not fails
      else 'FAILURES:\n  ' + '\n  '.join(fails))

if fails and __name__ == '__main__':
    raise SystemExit(1)
