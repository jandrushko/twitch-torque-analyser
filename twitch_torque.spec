# twitch_torque.spec
# Run with:  pyinstaller twitch_torque.spec

import sys
import os
from pathlib import Path

# Read the version from the package rather than repeating it here. The
# spec, the splash screen and the app title had already drifted apart once.
sys.path.insert(0, str(Path('.').resolve()))
from twitch_torque.version import TOOL_VERSION

block_cipher = None

# ── Locate Tcl/Tk data directories from the current Python environment ────────
# These must be explicitly bundled or tkinter fails on other machines.
import tkinter
TCL_ROOT = Path(tkinter.__file__).parent.parent.parent  # site-packages/../..

def find_tcl_tk():
    """Return list of (src, dest) tuples for tcl/tk data folders."""
    datas = []
    # Standard locations relative to Python install
    for candidate_base in [
        Path(sys.prefix),
        Path(sys.exec_prefix),
        TCL_ROOT,
    ]:
        for subdir in ['tcl', 'tk', 'lib']:
            full = candidate_base / 'lib' / subdir
            if full.exists():
                for item in full.iterdir():
                    if item.is_dir() and (item.name.startswith('tcl') or
                                          item.name.startswith('tk')):
                        datas.append((str(item), f'_tcl_data/{item.name}'))
            # Also check directly
            full2 = candidate_base / subdir
            if full2.exists() and full2.is_dir():
                if full2.name.startswith('tcl') or full2.name.startswith('tk'):
                    datas.append((str(full2), f'_tcl_data/{full2.name}'))

    # Windows: check DLLs folder for tcl/tk
    dlls = Path(sys.prefix) / 'DLLs'
    if dlls.exists():
        for item in dlls.iterdir():
            if item.suffix in ('.dll', '.pyd') and (
                    'tcl' in item.name.lower() or 'tk' in item.name.lower()):
                datas.append((str(item), '.'))

    # Windows: tcl/tk usually in lib/tcl8.x and lib/tk8.x under Python root
    lib_dir = Path(sys.prefix) / 'Lib'
    tcltk_dir = Path(sys.prefix) / 'tcl'
    if tcltk_dir.exists():
        for item in tcltk_dir.iterdir():
            datas.append((str(item), f'_tcl_data/{item.name}'))

    return datas

tcl_tk_datas = find_tcl_tk()

# ── Also add a runtime hook to set TCL_LIBRARY / TK_LIBRARY env vars ─────────
runtime_hook_content = '''
import os, sys

def _fix_tcl_tk():
    """Set TCL_LIBRARY and TK_LIBRARY so tkinter finds its data on any machine."""
    if not getattr(sys, "frozen", False):
        return
    base = sys._MEIPASS
    tcl_data = os.path.join(base, "_tcl_data")
    if not os.path.isdir(tcl_data):
        return
    # Find versioned subdirectories
    for name in os.listdir(tcl_data):
        full = os.path.join(tcl_data, name)
        if not os.path.isdir(full):
            continue
        if name.lower().startswith("tcl") and "TCL_LIBRARY" not in os.environ:
            os.environ["TCL_LIBRARY"] = full
        if name.lower().startswith("tk") and "TK_LIBRARY" not in os.environ:
            os.environ["TK_LIBRARY"] = full

_fix_tcl_tk()
'''

hook_path = 'rthook_tcltk.py'
with open(hook_path, 'w') as fh:
    fh.write(runtime_hook_content)

# ─────────────────────────────────────────────────────────────────────────────

a = Analysis(
    ['twitch_torque/__main__.py'],
    pathex=[str(Path('.').resolve())],
    binaries=[],
    datas=[
        ('twitch_torque/ITT.ico', 'twitch_torque'),
    ] + tcl_tk_datas,
    hiddenimports=[
        # Rust extension — included automatically if installed, gracefully
        # absent if not (pure-Python fallback kicks in)
        'spike2_parser',
        # tkinter
        'tkinter',
        'tkinter.ttk',
        'tkinter.filedialog',
        'tkinter.messagebox',
        'tkinter.simpledialog',
        'tkinter.scrolledtext',
        'tkinter.font',
        '_tkinter',
        # matplotlib backends
        'matplotlib.backends.backend_tkagg',
        'matplotlib.backends.backend_agg',
        # Pillow — required by matplotlib.colors
        'PIL',
        'PIL.Image',
        'PIL.ImageDraw',
        'PIL.ImageFont',
        'PIL.ImageTk',
        'PIL.BmpImagePlugin',
        'PIL.PngImagePlugin',
        # scipy
        'scipy.signal',
        'scipy.signal._upfirdn_apply',
        'scipy.signal.windows._windows',
        'scipy.special._ufuncs',
        'scipy.special._ufuncs_cxx',
        'scipy.special._ellip_harm_2',
        'scipy.linalg.blas',
        'scipy.linalg.lapack',
        'scipy.linalg._decomp_update',
        'scipy.linalg.cython_lapack',
        'scipy.linalg.cython_blas',
        'scipy._lib.messagestream',
        # numpy
        'numpy',
        'numpy.core._dtype_ctypes',
        # pandas
        'pandas',
        'pandas._libs.tslibs.timedeltas',
        'pandas._libs.tslibs.np_datetime',
        'pandas._libs.tslibs.nattype',
        'pandas._libs.skiplist',
        # our own package modules
        'twitch_torque',
        'twitch_torque.app',
        'twitch_torque.inspector',
        'twitch_torque.inspector_interaction',
        'twitch_torque.inspector_model',
        'twitch_torque.overlay_record',
        'twitch_torque.group',
        'twitch_torque.workflow',
        'twitch_torque.dataset_session',
        'twitch_torque.io',
        'twitch_torque.metrics',
        'twitch_torque.figures',
        'twitch_torque.levels',
        'twitch_torque.angles',
        'twitch_torque.inspector_angles',
        'twitch_torque.overlays',
        'twitch_torque.provenance',
        'twitch_torque.batch_defaults',
        'twitch_torque.exporter_va_v2',
        'twitch_torque.flip_polarity_v2',
        'twitch_torque.tk_compat',
        'twitch_torque.filters',
        'twitch_torque.settings',
        'twitch_torque.references',
        'twitch_torque.references_tab',
        'twitch_torque.results_summary',
        'twitch_torque.version',
        'twitch_torque.naming',
        'twitch_torque.reprocess',
        'twitch_torque.reprocess_currency',
        'twitch_torque.reprocess_runner',
        'twitch_torque.spike2_smr',
        'twitch_torque.filter_preview',
        'twitch_torque.stage2',
        'twitch_torque.splash_screen',
        # neo: .smr reading. Imported lazily inside spike2_smr, so name it
        # explicitly rather than rely on static analysis finding it.
        'neo',
        'neo.io',
        'neo.io.spike2io',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['rthook_tcltk.py'],
    excludes=[
        'PyQt5', 'PyQt6', 'PySide2', 'PySide6',
        'wx', 'gi', 'gtk',
        'IPython', 'ipykernel', 'notebook', 'jupyter',
        'sphinx', 'docutils',
        'cv2',
        'sklearn',
        'torch', 'tensorflow',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=f'Twitch Torque Analyser v{TOOL_VERSION}',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon='twitch_torque/ITT.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=f'Twitch Torque Analyser v{TOOL_VERSION}',
)
