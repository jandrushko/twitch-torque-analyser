"""
Spike2 text-export (.txt) parsing.

The pure-Python parser is the reference and always runs. The compiled Rust
parser (spike2_parser) is a port of it and must return exactly the same
result, bit for bit, or raise for exactly the same files.

Real exports are compared too when TWITCH_TXT_EXPORTS names a folder:
    TWITCH_TXT_EXPORTS=D:/studies/... python -m pytest tests -k real
"""
import glob
import os
import random

import numpy as np
import pytest

from twitch_torque import io as tio

LINES = [
    "SUMMARY", "",
    "ch1\twaveform\t0\t5000", "",
    "CHANNEL", "", "Waveform", "", "RawTorque",
    "START\t0\t0.0002",
] + [f"{i * 0.1:.4f}" for i in range(50)] + [
    "CHANNEL", "", "marker", "", "DigMark",
    '1.2000  "A???"',
    '2.4000\t"B???"\t66\t0\t0\t0',
    "",
]


def _check(ch, srcs, fs, stim):
    assert list(ch) == ['RawTorque']
    assert float(fs) == 5000.0
    assert list(srcs) == ['DigMark']
    assert np.array_equal(ch['RawTorque'], [float(f"{i * 0.1:.4f}") for i in range(50)])
    assert {k: list(v) for k, v in stim['DigMark'].items()} == {'A': [1.2], 'B': [2.4]}


@pytest.mark.parametrize('newline', ['\r\n', '\n', '\r'])
def test_python_parser(tmp_path, newline):
    p = tmp_path / 'export.txt'
    p.write_bytes(newline.join(LINES).encode('latin-1'))
    ch, srcs, fs, stim = tio._parse_file_python(str(p))
    _check(ch, srcs, fs, stim)
    assert ch.fs['RawTorque'] == 5000.0 and ch.t_start['RawTorque'] == 0.0


def test_parse_file_gives_the_same_result(tmp_path):
    p = tmp_path / 'export.txt'
    p.write_bytes('\r\n'.join(LINES).encode('latin-1'))
    _check(*tio.parse_file(str(p)))


def test_a_bad_sample_is_an_error_not_a_short_channel(tmp_path):
    bad = list(LINES)
    bad[20] = '0.1x'
    p = tmp_path / 'export.txt'
    p.write_bytes('\n'.join(bad).encode('latin-1'))
    with pytest.raises(ValueError, match="line 21: '0.1x'"):
        tio._parse_file_python(str(p))


# ── Rust must equal Python ──────────────────────────────────────────────────

def _rust():
    if not tio._RUST_AVAILABLE:
        pytest.skip('compiled spike2_parser not installed (optional)')
    import spike2_parser
    return spike2_parser


def _result(fn, path):
    try:
        ch, srcs, fs, stim = fn(path)
    except ValueError as exc:
        return ('error', str(exc))
    return ('ok',
            [(k, np.asarray(v, dtype=np.float64).tobytes()) for k, v in ch.items()],
            list(srcs), int(fs),
            [(s, [(c, [float(t) for t in ts]) for c, ts in d.items()])
             for s, d in dict(stim).items()])


def _random_export(rng: random.Random) -> bytes:
    q = lambda s: f'"{s}"' if rng.random() < 0.7 else s
    ws = lambda: rng.choice(['', ' ', '  ', '\t', '\xa0', '\x85'])
    num = lambda: rng.choice([
        f'{rng.uniform(-5, 5):.4f}', f'{rng.uniform(-1e3, 1e3):.6g}',
        f'{rng.uniform(-1, 1):.3e}', f'{rng.uniform(-1, 1):.17g}', '0', '-0',
        '1.', '.5', '+2.5', '1E+05', 'nan', 'inf', '-Infinity'])
    out = []
    if rng.random() < 0.8:
        out += [q('SUMMARY'), '']
        for c in range(rng.randint(0, 3)):
            kind = rng.choice(['Waveform', 'Evt+', 'Marker', 'waveform'])
            fs = rng.choice(['5000', '2000', '1e4', '0', 'abc', '5000.7', 'inf'])
            out.append('\t'.join([q(str(c + 1)), q(kind), q(f'ch{c}'), fs, q('mV')]))
        out.append('')
    names = ['EMG 1', 'RawTorque', 'DigMark', 'Keyboard', 'Torque\xb5', 'EMG 1']
    for _ in range(rng.randint(1, 5)):
        kind = rng.choice(['Waveform', 'Marker', 'Evt+', 'Event', 'TextMark', 'waveform'])
        out += ['\t'.join([q('CHANNEL'), q('1')]), q(kind), q(''),
                ws() + q(rng.choice(names)) + ws(), '']
        if kind.lower() == 'waveform':
            if rng.random() < 0.5:
                out.append('\t'.join([q('mV'), rng.choice(['5000', '50', '2e3', 'x'])]))
            if rng.random() < 0.9:
                out.append('\t'.join([q('START'), '0.0', rng.choice(
                    ['0.0002', '0.0005', '0', '-1', 'x', '0.00040000000000000002'])]))
            for _ in range(rng.randint(0, 30)):
                row = ws() + num() + ws()
                if rng.random() < 0.05:
                    row += '\t' + num()
                if rng.random() < 0.01:
                    row = rng.choice(['1_000', 'abc', '1.2.3', '\xb2'])
                out.append(row)
        else:
            for _ in range(rng.randint(0, 8)):
                t = rng.choice([f'{rng.uniform(0, 900):.6f}', '12', '1.2.3', '.', '-3.0'])
                code = rng.choice('ABCDEFGH\xe9"? ')
                sep = rng.choice([' ', '  ', '\t', '', '\xa0'])
                tail = rng.choice(['???"', '???', '??', '???"\t66\t0\t0\t0'])
                out.append(ws() + t + sep + rng.choice(['"', '']) + code + tail)
        out.append(rng.choice(['', '  ']))
    nl = rng.choice(['\n', '\r\n', '\r'])
    return nl.join(out).encode('latin-1')


def test_rust_matches_python_on_generated_exports(tmp_path):
    sp = _rust()
    rng = random.Random(20261216)
    p = tmp_path / 'g.txt'
    kinds = {'ok': 0, 'error': 0}
    for case in range(3000):
        data = _random_export(rng)
        p.write_bytes(data)
        want = _result(tio._parse_file_python, str(p))
        got = _result(sp.parse_file, str(p))
        assert got == want, f'case {case}:\n{data[:600]!r}'
        kinds[want[0]] += 1
    # Both outcomes must actually have been exercised.
    assert kinds['ok'] > 500 and kinds['error'] > 100, kinds


def test_rust_matches_python_on_the_unit_file(tmp_path):
    sp = _rust()
    for nl in ('\r\n', '\n', '\r'):
        p = tmp_path / 'export.txt'
        p.write_bytes(nl.join(LINES).encode('latin-1'))
        assert _result(sp.parse_file, str(p)) == _result(tio._parse_file_python, str(p))
        _check(*sp.parse_file(str(p)))


REAL = os.environ.get('TWITCH_TXT_EXPORTS')


@pytest.mark.skipif(not REAL, reason='set TWITCH_TXT_EXPORTS to a folder of real exports')
def test_rust_matches_python_on_real_exports():
    sp = _rust()
    pattern = os.environ.get('TWITCH_TXT_GLOB', '*_export.txt')
    files = sorted(glob.glob(os.path.join(REAL, '**', pattern), recursive=True),
                   key=os.path.getsize)
    files = files[:int(os.environ.get('TWITCH_TXT_LIMIT', len(files)))]
    print(f'{len(files)} exports, {sum(map(os.path.getsize, files)) / 1e6:.0f} MB')
    assert files
    for f in files:
        want = _result(tio._parse_file_python, f)
        assert want[0] == 'ok', (f, want)
        assert _result(sp.parse_file, f) == want, f


def test_source_folder_is_not_taken_for_the_compiled_module():
    """Run from the project root, `import spike2_parser` finds the Rust
    SOURCE folder as an empty namespace package."""
    try:
        import spike2_parser
    except ImportError:
        pytest.skip('no spike2_parser on the path')
    assert tio._RUST_AVAILABLE == callable(getattr(spike2_parser, 'parse_file', None))
