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
    changed, problems, retired = S.load(str(tmp_path))
    assert changed['plateau_min_ratio'] == 0.9
    assert any('not_a_setting' in m for m in problems)
    assert any('twelve' in m for m in problems)
    assert retired == []
    assert S.load(str(tmp_path / 'none')) is None


def test_a_retired_setting_is_named_with_its_replacement(tmp_path, defaults):
    """A settings file saved before 1.2.0 holds baseline_threshold. It is
    not a problem: the analyst is told what replaced it and that no result
    depends on it, and nothing else is affected."""
    S.set_value('submaximal_threshold', 80)
    p = S.save(str(tmp_path))
    S.set_value('submaximal_threshold', 90)
    data = json.load(open(p))
    data['settings']['baseline_threshold'] = 20.0
    data['settings']['pre_twitch_slope_limit'] = 40.0
    json.dump(data, open(p, 'w'))
    changed, problems, retired = S.load(str(tmp_path))
    assert problems == []
    assert changed == {'submaximal_threshold': 80}
    assert len(retired) == 2
    base = next(m for m in retired if m.startswith('Superimposed baseline threshold'))
    assert '20.0' in base and 'replaced in 1.2.0' in base
    assert S.BY_KEY['contraction_fraction'].label in base
    assert 'no result depends on it' in base
    slope = next(m for m in retired if m.startswith('MVC slope note'))
    assert S.BY_KEY['pre_twitch_va_error_limit'].label in slope


def test_every_retired_setting_is_gone_and_names_a_current_one():
    for key, (_label, _version, new, _what) in S.RETIRED.items():
        assert key not in S.BY_KEY
        assert new in S.BY_KEY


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


def test_a_recording_is_stale_only_if_modified_in_a_later_second(tmp_path):
    """last_processed is kept to the second. A recording last modified
    earlier in that same second is not modified since; one modified in a
    later second is. (Rounding down had made the first stale, so reopening
    a study rewrote its queue now and then.)"""
    from datetime import datetime
    from twitch_torque.dataset_session import FileEntry, STATUS_STALE
    rec = tmp_path / "rec.smr"
    rec.write_bytes(b"x")
    e = FileEntry(path=str(rec))
    e.mark_complete()
    processed = datetime.fromisoformat(e.last_processed).timestamp()
    os.utime(rec, (processed + 0.9, processed + 0.9))
    assert not e.check_stale()
    os.utime(rec, (processed + 1.2, processed + 1.2))
    assert e.check_stale() and e.status == STATUS_STALE


def test_saving_an_unchanged_queue_leaves_the_file_alone(tmp_path):
    """Every save once stamped a new last_modified, so opening a study
    rewrote its queue file whenever a second had passed since the last
    save. Now an unchanged queue is not written at all; a change is."""
    rec = tmp_path / "rawdata" / "rec.smr"
    rec.parent.mkdir()
    rec.write_bytes(b"x")
    deriv = str(tmp_path / "derivatives")
    ds = DatasetSession.load_or_create(deriv)
    ds.add_file(str(rec))
    assert ds.save()
    data = json.load(open(ds.json_path, encoding="utf-8"))
    data["last_modified"] = "2000-01-01T00:00:00"
    with open(ds.json_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    before = open(ds.json_path, "rb").read()
    again = DatasetSession.load_or_create(deriv)
    assert again.save()
    assert open(ds.json_path, "rb").read() == before
    assert again.last_modified == "2000-01-01T00:00:00"
    again.files[0].notes = "checked"
    assert again.save()
    after = json.load(open(ds.json_path, encoding="utf-8"))
    assert after["last_modified"] != "2000-01-01T00:00:00"
    assert after["files"][0]["notes"] == "checked"


def test_neo_units_message_is_filtered():
    from twitch_torque.spike2_smr import _drop_unit_message
    rec = logging.LogRecord('Neo', logging.WARNING, '', 0,
                            'Units "Nm" can not be converted to a quantity. x', None, None)
    other = logging.LogRecord('Neo', logging.WARNING, '', 0, 'something else', None, None)
    assert not _drop_unit_message(rec) and _drop_unit_message(other)
