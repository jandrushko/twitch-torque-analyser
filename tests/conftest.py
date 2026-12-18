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
