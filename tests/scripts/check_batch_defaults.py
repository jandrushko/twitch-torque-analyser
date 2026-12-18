"""
Batch defaults: channel preference, stim-code defaults, readiness flags.

Run:  python test_batch_defaults.py
"""
from twitch_torque import batch_defaults as B
from twitch_torque import settings as S

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


# ── Channel preference ───────────────────────────────────────────────────
check('picks RawTorque when present',
      B.choose_channel(['EMG 1', 'RawTorque', 'Position']),
      ('RawTorque', True))
check('case-insensitive match',
      B.choose_channel(['EMG 1', 'rawtorque']), ('rawtorque', True))
check('whitespace tolerated',
      B.choose_channel([' RawTorque ']), (' RawTorque ', True))
check('falls back and says so',
      B.choose_channel(['EMG 1', 'Position']), ('EMG 1', False))
check('no channels at all', B.choose_channel([]), (None, False))

# ── Stim codes ───────────────────────────────────────────────────────────
check('defaults tick A and F only',
      B.choose_codes(['A', 'B', 'C', 'F', 'G']), (['A', 'F'], []))
check('missing default reported',
      B.choose_codes(['A', 'B']), (['A'], ['F']))
check('none present',
      B.choose_codes(['B', 'C']), ([], ['A', 'F']))

# A saved selection must win, or re-opening a file would silently change
# which events were analysed.
check('saved selection wins over the default',
      B.choose_codes(['A', 'B', 'F'], saved=['B']), (['B'], []))
check('saved code absent today is reported',
      B.choose_codes(['A', 'F'], saved=['A', 'Z']), (['A'], ['Z']))

# ── Problem reporting ────────────────────────────────────────────────────
ok = dict(error='', channels=['RawTorque'], sources=['DigMark'],
          codes=['A', 'F'], channel='RawTorque', channel_ok=True,
          ticked=['A', 'F'], missing=[])
check('a good file has no problems', B.problems(ok), [])

bad_ch = dict(ok, channel='EMG 1', channel_ok=False)
check('wrong channel is flagged', len(B.problems(bad_ch)), 1)
check('wrong channel names the fallback',
      "would use 'EMG 1'" in B.problems(bad_ch)[0], True)

no_code = dict(ok, codes=['A'], ticked=['A'], missing=['F'])
check('missing code flagged', B.problems(no_code), ['missing stim code(s): F'])

none_ticked = dict(ok, codes=['B'], ticked=[], missing=['A', 'F'])
check('no usable codes flagged twice', len(B.problems(none_ticked)), 2)

check('unreadable short-circuits',
      B.problems(dict(ok, error='boom')), ['unreadable: boom'])

# ── Settings wiring ──────────────────────────────────────────────────────
check('channel setting reaches the module',
      S.get('preferred_torque_channel'), 'RawTorque')
check('codes setting reaches the module',
      S.get('default_stim_codes'), 'A,F')

S.set_value('default_stim_codes', ' A , F , G ')
check('whitespace stripped from codes', B.wanted_codes(), ['A', 'F', 'G'])
S.set_value('preferred_torque_channel', 'Torque2')
check('channel preference is live',
      B.choose_channel(['Torque2', 'RawTorque']), ('Torque2', True))

for s in S.SETTINGS:
    S.set_value(s.key, s.default)
check('restored', (B.PREFERRED_TORQUE_CHANNEL, B.wanted_codes()),
      ('RawTorque', ['A', 'F']))

print('ALL CHECKS PASSED' if not fails
      else 'FAILURES:\n  ' + '\n  '.join(fails))

if fails and __name__ == '__main__':
    raise SystemExit(1)
