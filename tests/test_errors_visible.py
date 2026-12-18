"""Failures that used to be silent now reach the analyst."""
import json
import logging
import os

import pytest

from twitch_torque import settings as S
from twitch_torque.dataset_session import DatasetSession


@pytest.fixture
def defaults():
    yield
    for s in S.SETTINGS:
        S.set_value(s.key, s.default)


def test_settings_round_trip_and_problems(tmp_path, defaults):
    S.set_value('plateau_min_ratio', 0.9)
    p = S.save(str(tmp_path))
    S.set_value('plateau_min_ratio', 0.8)
    data = json.load(open(p))
    data['settings']['not_a_setting'] = 1
    data['settings']['va_gap_max'] = 'twelve'
    json.dump(data, open(p, 'w'))
    changed, problems = S.load(str(tmp_path))
    assert changed['plateau_min_ratio'] == 0.9
    assert any('not_a_setting' in m for m in problems)
    assert any('twelve' in m for m in problems)
    assert S.load(str(tmp_path / 'none')) is None


def test_unreadable_settings_raise(tmp_path):
    (tmp_path / S.CONFIG_NAME).write_text('{broken')
    with pytest.raises(S.SettingsError):
        S.load(str(tmp_path))


def test_unreadable_queue_is_kept_not_overwritten(tmp_path):
    ds = DatasetSession(str(tmp_path))
    ds.add_file(str(tmp_path / 'a.smr'))
    assert ds.save()
    with open(ds.json_path, 'a') as fh:
        fh.write('garbage')
    ds2 = DatasetSession.load_or_create(str(tmp_path))
    assert ds2.load_warning and ds2.files == []
    backups = [f for f in os.listdir(os.path.dirname(ds.json_path)) if '.unreadable-' in f]
    assert len(backups) == 1
    kept = open(os.path.join(os.path.dirname(ds.json_path), backups[0])).read()
    assert 'a.smr' in kept


def test_failed_queue_save_is_reported(tmp_path, monkeypatch):
    msgs = []
    monkeypatch.setattr(DatasetSession, 'on_error', staticmethod(msgs.append))
    blocker = tmp_path / 'file'
    blocker.write_text('x')                  # a file where a folder must go
    ds = DatasetSession(str(blocker))
    assert ds.save() is False
    assert msgs and ds.save_error


def test_neo_units_message_is_filtered():
    from twitch_torque.spike2_smr import _drop_unit_message
    rec = logging.LogRecord('Neo', logging.WARNING, '', 0,
                            'Units "Nm" can not be converted to a quantity. x', None, None)
    other = logging.LogRecord('Neo', logging.WARNING, '', 0, 'something else', None, None)
    assert not _drop_unit_message(rec) and _drop_unit_message(other)
