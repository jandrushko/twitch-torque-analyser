"""The study's export log (exporter_va_v2.log_export) survives older shapes."""
import csv
import os

from twitch_torque import exporter_va_v2 as E


def _rows(path):
    with open(path, newline='', encoding='utf-8-sig') as fh:
        return list(csv.reader(fh))


def _log(tmp_path, text):
    deriv = tmp_path / 'derivatives'
    deriv.mkdir()
    path = deriv / E.PROVENANCE_LOG
    path.write_text(text, encoding='utf-8-sig')
    return str(deriv), str(path)


def test_rows_longer_than_their_header_are_kept(tmp_path):
    # Before 1.2.0 rows were appended without checking the header, so a
    # setting added between versions left rows longer than the header.
    # Reading that back used to fail the whole export with
    # "dict contains fields not in the fieldnames: None".
    deriv, path = _log(tmp_path,
                       'exported_at,trials_csv,n_trials,a\r\n'
                       '2026-01-01,x.csv,10,1\r\n'
                       '2026-02-01,y.csv,12,1,2\r\n')
    E.log_export(deriv, os.path.join(deriv, 'z.csv'), n_trials=5,
                 record={'mode': 'interactive'})
    rows = _rows(path)
    head = rows[0]
    assert 'unlabelled_1' in head
    old = {r[head.index('trials_csv')]: r for r in rows[1:]}
    assert old['y.csv'][head.index('unlabelled_1')] == '2'
    assert old['x.csv'][head.index('a')] == '1'
    assert rows[-1][head.index('trials_csv')] == 'z.csv'
    assert all(len(r) == len(head) for r in rows)


def test_a_log_is_widened_once_and_then_appended(tmp_path):
    deriv, path = _log(tmp_path, 'exported_at,trials_csv,n_trials\r\n2026-01-01,x.csv,10\r\n')
    E.log_export(deriv, os.path.join(deriv, 'y.csv'), n_trials=1, record={})
    E.log_export(deriv, os.path.join(deriv, 'z.csv'), n_trials=2, record={})
    rows = _rows(path)
    assert [r[rows[0].index('trials_csv')] for r in rows[1:]] == ['x.csv', 'y.csv', 'z.csv']
    assert sum(r[0] == 'exported_at' for r in rows) == 1


def test_an_empty_log_gets_one_header(tmp_path):
    deriv, path = _log(tmp_path, '')
    E.log_export(deriv, os.path.join(deriv, 'y.csv'), n_trials=1, record={})
    rows = _rows(path)
    assert sum(r[0] == 'exported_at' for r in rows) == 1 and len(rows) == 2
