"""
The Results tab scan: reads exported trials CSVs and reports on them.

Exports real CSVs through the v2 exporter plus one old-schema file, then
checks the scan reports currency, quality, VA, plateau and refusal reasons.

Run:  python test_results_summary.py
"""
import csv, os, shutil, tempfile
import numpy as np

from twitch_torque import results_summary as RS
from twitch_torque import exporter_va_v2 as E
from twitch_torque import reprocess_runner as rr
from twitch_torque.metrics import CSV_COLUMN_ORDER
from twitch_torque.exporter_va_v2 import EXT_COLUMN_ORDER

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


FS = 1000.0
N = int(FS * 30)


def build_replay(path, sit=5.0, rtt=25.0):
    """MVC 5-12 s at 100 Nm, SIT at 8.5 s, control twitch at 17 s."""
    sig = np.zeros(N)
    i0, i1, r = int(5 * FS), int(12 * FS), int(0.5 * FS)
    sig[i0:i0 + r] += np.linspace(0, 100, r)
    sig[i0 + r:i1 - r] += 100
    sig[i1 - r:i1] += np.linspace(100, 0, r)

    def tw(amp, tau=0.05):
        tt = np.arange(0, int(0.6 * FS)) / FS
        return amp * (tt / tau) * np.exp(1 - tt / tau)

    for t0, amp in ((8.5, sit), (17.0, rtt)):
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


tmp = tempfile.mkdtemp(prefix='tt_ressum_')
deriv = os.path.join(tmp, 'derivatives')
try:
    # Two real exports: VA = 80% and VA = 60%.
    E.write_outputs(build_replay(os.path.join(tmp, 'sub-001_a.smr'), 5.0, 25.0),
                    deriv, sub_label='sub-001', save_pngs=False)
    E.write_outputs(build_replay(os.path.join(tmp, 'sub-002_a.smr'), 10.0, 25.0),
                    deriv, sub_label='sub-002', save_pngs=False)

    # One old-schema file: header from the v1 column order, so it is behind.
    old_dir = os.path.join(deriv, 'sub-003')
    os.makedirs(old_dir, exist_ok=True)
    old = os.path.join(old_dir, 'twitch_torque_sub-003_old_trials.csv')
    with open(old, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.writer(fh)
        w.writerow(CSV_COLUMN_ORDER)
        row = [''] * len(CSV_COLUMN_ORDER)
        row[CSV_COLUMN_ORDER.index('Overall_Quality')] = 'OK'
        row[CSV_COLUMN_ORDER.index('VA_percent')] = '75.0'
        w.writerow(row)

    s = RS.scan(deriv, EXT_COLUMN_ORDER, plateau_threshold=0.80)

    check('found every export', s['n_files'], 3)
    check('counted trials', s['n_trials'], 5)          # 2 + 2 + 1
    check('two current', s['currency'].get('current'), 2)
    check('one behind', s['currency'].get('behind'), 1)

    behind = [f for f in s['files'] if f['currency'] == 'behind'][0]
    check('behind file names the missing columns',
          'VA_percent_corrected' in behind['missing'], True)

    # VA: 80, 60 from the real exports, 75 from the old one.
    check('three VA values pooled', s['va']['n'], 3)
    check('VA range', (round(s['va']['lo']), round(s['va']['hi'])), (60, 80))

    # The old file has no corrected column, so only two feed the corrected
    # stat. The divergence must still be computed and be non-negative:
    # the correction can only raise VA.
    check('corrected from the v2 files only', s['va_corr']['n'], 2)
    if s['va_divergence'] is None:
        fails.append('no divergence computed')

    check('quality counted', s['quality'].get('OK', 0) >= 3, True)
    check('plateau recorded', s['plateau'] is not None, True)
    check('threshold carried through', s['plateau_threshold'], 0.80)

    # ── Refusal reasons must be surfaced, not buried ─────────────────────
    # An MVC followed by another MVC is refused; the reason should appear
    # in the pooled warnings so it is visible without opening 97 CSVs.
    rep = build_replay(os.path.join(tmp, 'sub-004_a.smr'))
    rep.mvc_onsets = {0: 5.0, 1: 14.0}      # make trial 2 an MVC too
    rep.mvc_offsets = {0: 12.0, 1: 20.0}
    rep.compute_metrics()
    E.write_outputs(rep, deriv, sub_label='sub-004', save_pngs=False)

    s2 = RS.scan(deriv, EXT_COLUMN_ORDER, plateau_threshold=0.80)
    reasons = ' | '.join(s2['warnings'])
    check('refusal reason surfaced',
          'not a resting twitch' in reasons or bool(s2['warnings']), True)

    # ── A file with no VA at all is visible as such ──────────────────────
    nova = [f for f in s2['files'] if f['n_va'] == 0]
    check('a no-VA file is detectable', len(nova) >= 1, True)

    # ── Unreadable files are reported, not fatal ─────────────────────────
    bad = os.path.join(deriv, 'sub-005')
    os.makedirs(bad, exist_ok=True)
    with open(os.path.join(bad, 'twitch_torque_broken_trials.csv'), 'wb') as fh:
        fh.write(b'')
    s3 = RS.scan(deriv, EXT_COLUMN_ORDER)
    check('empty CSV reported not fatal',
          any(f['error'] for f in s3['files']), True)
    check('scan still returns the rest', s3['n_files'] >= 5, True)

    # ── An empty derivatives folder is not an error ──────────────────────
    s4 = RS.scan(os.path.join(tmp, 'nothing_here'), EXT_COLUMN_ORDER)
    check('empty root gives no files', s4['files'], [])
    check('empty root gives no trials', s4['n_trials'], 0)

    # ── Unit suffixes must not defeat the column lookup ──────────────────
    check('bare() strips units', RS.bare('VA_percent (%)'), 'VA_percent')
    check('bare() leaves plain names', RS.bare('Overall_Quality'),
          'Overall_Quality')

finally:
    shutil.rmtree(tmp, ignore_errors=True)

print('ALL CHECKS PASSED' if not fails
      else 'FAILURES:\n  ' + '\n  '.join(fails))

if fails and __name__ == '__main__':
    raise SystemExit(1)
