"""
Tests for the pure reprocess modules. No Tk, no disk, no recordings.

Run:  python test_reprocess_pure.py
"""
import os
from twitch_torque import reprocess as rp
from twitch_torque import reprocess_currency as rc
from twitch_torque.metrics import CSV_COLUMN_ORDER
from twitch_torque.exporter_va_v2 import EXT_COLUMN_ORDER

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


# ── currency ─────────────────────────────────────────────────────────────────
# A v1.0.3 CSV carries CSV_COLUMN_ORDER; the current schema is the v2 one.
old_header_with_units = ['Index', 'StimTime (s)', 'VA_percent (%)', 'Peak (Nm)']
check('absent', rc.classify(None, EXT_COLUMN_ORDER), rc.ABSENT)

missing = rc.missing_columns(CSV_COLUMN_ORDER, EXT_COLUMN_ORDER)
check('v1 output is behind', rc.classify(CSV_COLUMN_ORDER, EXT_COLUMN_ORDER),
      rc.BEHIND)
check('v2 output is current', rc.classify(EXT_COLUMN_ORDER, EXT_COLUMN_ORDER),
      rc.CURRENT)
check('exactly the added cols missing', sorted(missing), sorted(['JointPosition', 'Marks_Unconfirmed', 'Trial_Viewed',
    'VA_percent_corrected', 'VA_Warning', 'VA_Control_Index',
    'VA_Control_Gap', 'VA_Gap_Reference', 'T_at_Stim', 'Plateau_Ratio',
    'PreTwitch_Slope', 'PreTwitch_VA_Error']))

# Unit suffixes must not be mistaken for missing columns.
check('unit suffix stripped',
      'Peak' in rc.missing_columns(old_header_with_units, ['Peak']), False)


# ── resolve ──────────────────────────────────────────────────────────────────
# Paths built for whichever OS runs the check.
_J = os.path.join
STUDY, OLD = _J(os.sep, 'study'), _J(os.sep, 'old')
PRESENT = {_J(STUDY, 'sub-001.smr'), _J(OLD, 'sub-001.smr')}
_ex = lambda p: p in PRESENT                                    # noqa: E731

sess_ok = {
    'source_file': '../../sub-001.smr',
    'source_file_abs_hint': _J(OLD, 'sub-001.smr'),
    'torque_channel': 'RawTorque',
    'inspector_session': {'onsets': {'0': 1.0}},
}

s, path, _ = rp.resolve_source(sess_ok, _J(STUDY, 'derivatives', 'sub-001'), _ex)
check('source resolves relative', (s, path), (rp.OK, _J(STUDY, 'sub-001.smr')))

# Written on Windows, read anywhere.
s, path, _ = rp.resolve_source(dict(sess_ok, source_file='..\\..\\sub-001.smr'),
                               _J(STUDY, 'derivatives', 'sub-001'), _ex)
check('backslash relative path resolves', (s, path), (rp.OK, _J(STUDY, 'sub-001.smr')))

s, path, _ = rp.resolve_source(sess_ok, _J(os.sep, 'elsewhere', 'deriv'), _ex)
check('source falls back to hint', (s, path),
      (rp.REPAIRED, _J(OLD, 'sub-001.smr')))

s, path, _ = rp.resolve_source(
    {'source_file': 'nope.smr', 'source_file_abs_hint': _J(os.sep, 'gone.smr')},
    _J(os.sep, 'x'), _ex)
check('source missing is skip', (s, path), (rp.SKIP, None))

check('channel present',
      rp.resolve_channel(sess_ok, ['EMG 1', 'RawTorque'])[0], rp.OK)
check('channel case-repaired',
      rp.resolve_channel(sess_ok, ['EMG 1', 'rawtorque '])[:2],
      (rp.REPAIRED, 'rawtorque '))
check('channel absent is skip',
      rp.resolve_channel(sess_ok, ['EMG 1', 'Position'])[0], rp.SKIP)

check('marked session', rp.has_marks(sess_ok), True)
check('unmarked session', rp.has_marks(dict(sess_ok, inspector_session={'onsets': {}})), False)


print('FAILURES:\n  ' + '\n  '.join(fails) if fails else 'ALL CHECKS PASSED')
print(f'\nColumns a v1.0.3 output would be missing ({len(missing)}):')
for c in missing:
    print('  ', c)

if fails and __name__ == '__main__':
    raise SystemExit(1)
