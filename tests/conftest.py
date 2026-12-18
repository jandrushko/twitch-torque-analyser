import pytest


@pytest.fixture(scope='session')
def tk_root():
    """One Tk root for the whole run: on Windows, creating a Tk root after
    another has been destroyed can fail ('invalid command name
    tcl_findLibrary'), so test modules must not each make their own."""
    tk = pytest.importorskip('tkinter')
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'no display: {exc}')
    root.withdraw()
    import matplotlib
    matplotlib.use('TkAgg')
    yield root
    root.destroy()


@pytest.fixture
def insp(tk_root):
    """An inspector on a synthetic recording (tests/test_levels._recording):
    stimuli at 5 s (rest), 12 s (on an MVC) and 16 s (rest)."""
    from tests.test_levels import _recording, FS
    from twitch_torque.inspector import TwitchInspectorWindow
    sig = _recording(250.0, 70.0)
    w = TwitchInspectorWindow(
        parent=tk_root, sig=sig.copy(), fs=FS, times=[5.0, 12.0, 16.0],
        codes=['A', 'F', 'A'], input_file='x.smr', channel_data={'RawTorque': sig.copy()},
        torque_channel='RawTorque', on_finish=lambda i: None, session_data=None,
        sig_raw=sig.copy(), filter_settings={})
    w.auto_place_enabled = False
    yield w
    w.window.destroy()


