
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
