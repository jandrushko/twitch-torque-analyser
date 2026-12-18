"""
twitch_torque.app
~~~~~~~~~~~~~~~~~
TwitchTorqueApp — main GUI application.

Tabs
----
  Dataset Setup      — folder configuration + file queue with status tracking
  File Processing    — load, filter, inspect a single file
  Results Summary    — per-dataset progress and output log
"""

from __future__ import annotations
import os
import re
import sys
import json
import pathlib
import datetime
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

import numpy as np
import matplotlib
matplotlib.use("TkAgg")

from .dataset_session import (
    DatasetSession, FileEntry,
    STATUS_NOT_STARTED,
    STATUS_LABELS, STATUS_COLOURS,
)
from .tk_compat import bind_context_menu, bind_horizontal_wheel
from .references_tab import ReferencesMixin
from . import settings as app_settings
from . import batch_defaults
from . import naming
from .filters import (
    DEFAULT_FILTER_SETTINGS, build_filter_fn,
    describe as filter_describe,
)
from .io import parse_file

# Heavy sub-modules are imported lazily (first use) so the main window
# appears quickly.  Type annotations use string literals to avoid forcing
# the import at class-definition time.
def _get_inspector():
    from .inspector import TwitchInspectorWindow
    return TwitchInspectorWindow

def _get_write_outputs():
    # v2: revised voluntary-activation logic (verified control-twitch pairing,
    # plateau correction, VA_Warning). Swap back to `.exporter` to compare.
    from .exporter_va_v2 import write_outputs
    return write_outputs

def _get_stage2_mixin():
    from .stage2 import Stage2Mixin
    return Stage2Mixin

from .version import TOOL_VERSION

#: Sentinel meaning "do not filter on this field".
QUEUE_FILTER_ALL = "All"


class TwitchTorqueApp(_get_stage2_mixin(), ReferencesMixin):
    """Main application window for the Twitch Torque Analysis Tool."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"Twitch Torque Analyser  v{TOOL_VERSION}")
        try:
            import pathlib as _pl, sys as _sys
            _base = (_pl.Path(_sys._MEIPASS) if getattr(_sys, 'frozen', False)
                     else _pl.Path(__file__).parent)
            _ico = _base / 'ITT.ico'
            if _ico.exists():
                self.root.iconbitmap(str(_ico))
        except Exception:
            pass

        # A queue save that fails must reach the analyst.
        DatasetSession.on_error = self._dataset_save_failed

        # ── App-level state ───────────────────────────────────────────────────
        self.file_path         = tk.StringVar()
        self.derivatives_path  = tk.StringVar()
        self._rawdata_path     = tk.StringVar()
        self._dataset: DatasetSession | None = None
        self._current_file_entry: FileEntry | None = None
        self._queue_progress_var = tk.StringVar(value="No files loaded")
        self._inspector_open = False
        self._inspector_window_ref = None   # type: ignore[assignment]  # TwitchInspectorWindow | None

        # Filter settings persisted between files. Defaults to ON. Only the
        # settings are kept: the filter itself is built when the inspector
        # opens, at the torque channel's own sampling rate (every cutoff is
        # relative to Nyquist, and channels and files can differ).
        self._last_filter_settings = dict(DEFAULT_FILTER_SETTINGS)

        # ── Build UI ─────────────────────────────────────────────────────────
        self._build_menu()
        self._build_notebook()
        self._make_window_fullscreen()

    # ═════════════════════════════════════════════════════════════════════════
    # Window setup
    # ═════════════════════════════════════════════════════════════════════════

    def _make_window_fullscreen(self):
        try:
            if sys.platform in ("win32", "darwin"):
                self.root.state("zoomed")
            else:
                self.root.attributes("-zoomed", True)
        except Exception:
            self.root.geometry("1400x900")

    # ═════════════════════════════════════════════════════════════════════════
    # Menu bar
    # ═════════════════════════════════════════════════════════════════════════

    def _build_menu(self):
        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)

        file_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(label="Open Study Folder…",
                              command=self._open_study_folder)
        file_menu.add_command(label="Add File(s) to Queue…",
                              command=self._browse_add_files)
        file_menu.add_separator()
        file_menu.add_command(label="Set Derivatives Folder…",
                              command=self._browse_derivatives_folder)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.quit)

        help_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Help", menu=help_menu)
        help_menu.add_command(label="About", command=self._show_about)

    # ═════════════════════════════════════════════════════════════════════════
    # Notebook (tabs)
    # ═════════════════════════════════════════════════════════════════════════

    def _build_notebook(self):
        _nb_style = ttk.Style()
        _nb_style.configure("TT.TNotebook",         tabposition="n")
        _nb_style.configure("TT.TNotebook.Tab",     anchor="center", padding=[24, 5])
        _nb_style.configure("TT.TNotebook.Tab",     font=("TkDefaultFont", 10))

        self.notebook = ttk.Notebook(self.root, style="TT.TNotebook")
        self.notebook.pack(fill="both", expand=True)

        # ── Derivatives status bar (below tabs) ───────────────────────────────
        self._deriv_bar = tk.Label(
            self.root,
            text="⚠  Derivatives folder not set — File → Set Derivatives Folder",
            bg="#d9534f", fg="white", anchor="w", padx=10, pady=3,
            font=("TkDefaultFont", 9))
        self._deriv_bar.pack(fill="x")
        self._deriv_bar.bind("<Button-1>",
                             lambda e: self._browse_derivatives_folder())

        # Tab 0 — Dataset Setup
        self.tab_dataset = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_dataset, text="  📂  Dataset Setup  ")
        self._build_dataset_tab(self.tab_dataset)

        # Tab 1 — File Processing
        self.tab_processing = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_processing, text="  ⚙️  File Processing  ")
        self._build_processing_tab(self.tab_processing)

        # Tab 2 — Results Summary
        self.tab_results = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_results, text="  📊  Results Summary  ")
        self._build_results_tab(self.tab_results)

        # Tab 3 — Group Analysis (Stage 2)
        self.tab_stage2 = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_stage2,
                          text="  📈  Group Analysis (Stage 2)  ")
        self._stage2_built = False

        # Tab 4 — References & guidance (built eagerly; it is only text)
        self.tab_refs = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_refs, text="  📚  References  ")
        self._build_references_tab(self.tab_refs)

        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _on_tab_changed(self, *_):
        tab = self.notebook.index(self.notebook.select())
        if tab == 2:
            self._refresh_results_tab()
        elif tab == 3:
            # Lazy-build Stage 2 on first visit
            if not self._stage2_built:
                self._build_stage2_tab(self.tab_stage2)
                self._stage2_built = True
            # Sync derivatives path if set after Stage 2 was built
            if hasattr(self, '_s2_deriv_var'):
                d = self.derivatives_path.get()
                if d and not self._s2_deriv_var.get():
                    self._s2_deriv_var.set(d)

    # ═════════════════════════════════════════════════════════════════════════
    # Tab 0 — Dataset Setup
    # ═════════════════════════════════════════════════════════════════════════

    def _build_dataset_tab(self, parent):

        # ── Step 1: Folder setup ─────────────────────────────────────────────
        step1 = tk.LabelFrame(parent, text="Step 1 — Open Dataset",
                              padx=8, pady=6)
        step1.pack(fill='x', padx=12, pady=(12, 4))

        # Quick open
        top_row = tk.Frame(step1)
        top_row.pack(fill='x', pady=(0, 6))
        tk.Button(top_row, text="📂  Open study folder",
                  font=("TkDefaultFont", 9, "bold"),
                  command=self._open_study_folder).pack(side='left', padx=(0, 10))
        tk.Label(top_row,
                 text="Auto-detects rawdata/ and derivatives/ subfolders",
                 fg="grey").pack(side='left')

        ttk.Separator(step1, orient='horizontal').pack(fill='x', pady=4)
        tk.Label(step1, text="Or set manually:", fg="#555").pack(anchor='w')

        # Raw data row
        raw_row = tk.Frame(step1)
        raw_row.pack(fill='x', pady=(4, 2))
        tk.Label(raw_row, text="Raw data folder:", width=18,
                 anchor='w').pack(side='left')
        self._raw_ok = tk.Label(raw_row, text="Not set", fg="#888", width=8)
        self._raw_ok.pack(side='right')
        tk.Button(raw_row, text="Browse…",
                  command=self._browse_raw_folder).pack(side='right', padx=(4, 0))
        tk.Entry(raw_row, textvariable=self._rawdata_path,
                 state="readonly", fg="#555").pack(
            side='left', fill='x', expand=True, padx=(4, 4))

        # Derivatives row
        deriv_row = tk.Frame(step1)
        deriv_row.pack(fill='x', pady=(2, 4))
        tk.Label(deriv_row, text="Derivatives folder:", width=18,
                 anchor='w').pack(side='left')
        self._deriv_ok = tk.Label(deriv_row, text="Not set", fg="#888", width=8)
        self._deriv_ok.pack(side='right')
        tk.Button(deriv_row, text="Browse…",
                  command=self._browse_derivatives_folder).pack(
            side='right', padx=(4, 0))
        tk.Entry(deriv_row, textvariable=self.derivatives_path,
                 state="readonly", fg="#555").pack(
            side='left', fill='x', expand=True, padx=(4, 4))

        def _status_update(*_):
            self._raw_ok.config(
                **({"text": "✅", "fg": "#5cb85c"} if self._rawdata_path.get()
                   else {"text": "Not set", "fg": "#888"}))
            self._deriv_ok.config(
                **({"text": "✅", "fg": "#5cb85c"} if self.derivatives_path.get()
                   else {"text": "Not set", "fg": "#888"}))
            self._update_deriv_status_bar()
        self._rawdata_path.trace_add("write", _status_update)
        self.derivatives_path.trace_add("write", _status_update)

        # ── Step 2: File Queue ────────────────────────────────────────────────
        step2 = tk.LabelFrame(parent,
            text="Step 2 — File Queue  (double-click a row to load and inspect)",
            padx=6, pady=4)
        step2.pack(fill='both', expand=True, padx=12, pady=(0, 8))

        # Toolbar
        tb = tk.Frame(step2)
        tb.pack(fill='x', pady=(0, 4))
        tk.Button(tb, text="+ Add file(s)",
                  command=self._browse_add_files).pack(side='left', padx=(0, 4))
        tk.Button(tb, text="+ Add folder",
                  command=self._browse_add_folder).pack(side='left', padx=(0, 4))
        tk.Button(tb, text="🔄 Refresh",
                  command=self._queue_refresh_from_raw).pack(side='left', padx=(0, 4))
        tk.Button(tb, text="Remove selected",
                  command=self._queue_remove_selected).pack(side='left', padx=(0, 4))
        tk.Button(tb, text="▲", command=self._queue_move_up,
                  width=2).pack(side='left')
        tk.Button(tb, text="▼", command=self._queue_move_down,
                  width=2).pack(side='left', padx=(2, 12))

        tk.Button(tb, text="🔎  Check batch readiness",
                  command=self._check_batch_readiness).pack(side='left',
                                                            padx=(0, 4))

        tk.Button(tb, text="▶  Load & Inspect selected",
                  bg='#4caf50', fg='white',
                  font=('TkDefaultFont', 9, 'bold'),
                  command=lambda: self._queue_on_double_click(None)
                  ).pack(side='left', padx=(0, 4))

        # ── Filter row ────────────────────────────────────────────────────────
        # Three controls rather than one, because they answer different
        # questions: what still needs doing (status), which format (type),
        # and where is that one file (find). They combine with AND.
        q_filter = tk.Frame(step2)
        q_filter.pack(fill='x', pady=(0, 4))

        self._qf_status = tk.StringVar(value=QUEUE_FILTER_ALL)
        self._qf_type   = tk.StringVar(value=QUEUE_FILTER_ALL)
        self._qf_text   = tk.StringVar(value="")

        tk.Label(q_filter, text="Status", fg="#555").pack(side='left',
                                                          padx=(0, 2))
        self._qf_status_dd = ttk.Combobox(
            q_filter, textvariable=self._qf_status, state="readonly", width=16,
            values=[QUEUE_FILTER_ALL] + [STATUS_LABELS.get(s, s) for s in
                                         STATUS_COLOURS])
        self._qf_status_dd.pack(side='left')

        tk.Label(q_filter, text="Type", fg="#555").pack(side='left',
                                                        padx=(8, 2))
        self._qf_type_dd = ttk.Combobox(
            q_filter, textvariable=self._qf_type, state="readonly", width=10,
            values=[QUEUE_FILTER_ALL])
        self._qf_type_dd.pack(side='left')

        tk.Label(q_filter, text="Find", fg="#555").pack(side='left',
                                                        padx=(8, 2))
        tk.Entry(q_filter, textvariable=self._qf_text, width=24
                 ).pack(side='left')

        tk.Button(q_filter, text="Clear", width=6,
                  command=self._queue_filter_clear).pack(side='left',
                                                         padx=(6, 0))

        self._qf_count_var = tk.StringVar(value="")
        tk.Label(q_filter, textvariable=self._qf_count_var, fg="#555"
                 ).pack(side='left', padx=(10, 0))

        # Redrawing on every change keeps the count honest as you type.
        for _var in (self._qf_status, self._qf_type, self._qf_text):
            _var.trace_add("write", lambda *_a: self._queue_refresh())

        # Progress label
        tk.Label(step2, textvariable=self._queue_progress_var,
                 fg="grey", anchor="w").pack(side='bottom', fill='x', pady=(2, 0))

        # Treeview — BIDS fields (sub, ses, limb) parsed from filename
        q_cols = ("status", "sub", "ses", "limb", "file",
                  "stim_codes", "channel", "last_processed", "filetype",
                  "size", "date", "path")
        tree_frame = tk.Frame(step2)
        tree_frame.pack(fill='both', expand=True)

        self._queue_tree = ttk.Treeview(
            tree_frame, columns=q_cols, show="headings",
            height=16, selectmode="extended")

        # Sortable columns
        # "size" sorts numerically by raw bytes stored in the hidden "_size_bytes"
        # tag rather than lexicographically on the display string (e.g. "80 MB"
        # must sort above "90 KB").
        _sort_state = {}
        def _sort_by(col):
            reverse = _sort_state.get(col, False)
            if col == "size":
                # Pull raw byte count from the item's first tag that is a digit string
                def _size_key(iid):
                    for tag in self._queue_tree.item(iid, "tags"):
                        if isinstance(tag, str) and tag.startswith("_bytes_"):
                            try:
                                return int(tag[7:])
                            except ValueError:
                                pass
                    return -1
                items = [(self._queue_tree.set(iid, col), iid)
                         for iid in self._queue_tree.get_children()]
                items.sort(key=lambda x: _size_key(x[1]), reverse=reverse)
            else:
                items = [(self._queue_tree.set(iid, col), iid)
                         for iid in self._queue_tree.get_children()]
                items.sort(key=lambda x: x[0].lower(), reverse=reverse)
            for i, (_, iid) in enumerate(items):
                self._queue_tree.move(iid, "", i)
            _sort_state[col] = not reverse
            # Arrow on the sorted heading, stripped from all the others, so the
            # current sort is visible without clicking to find out.
            arrow = " ▲" if not reverse else " ▼"
            for c in q_cols:
                self._queue_tree.heading(
                    c, text=self._queue_tree.heading(c)["text"].rstrip(" ▲▼"))
            self._queue_tree.heading(
                col, text=self._queue_tree.heading(col)["text"] + arrow)

        for col, text, width, stretch in [
            ("status",         "Status",          120, False),
            ("sub",            "Subject",          80, False),
            ("ses",            "Session",          70, False),
            ("limb",           "Limb",             70, False),
            ("file",           "File",            240, False),
            ("stim_codes",     "Stim codes",      110, False),
            ("channel",        "Torque channel",  120, False),
            ("last_processed", "Last processed",  130, False),
            ("filetype",       "Type",             55, False),
            ("size",           "Size",             72, False),
            ("date",           "Modified",        130, False),
            ("path",           "Full path",       900, False),
        ]:
            self._queue_tree.heading(col, text=text,
                                     command=lambda c=col: _sort_by(c))
            self._queue_tree.column(col, width=width, stretch=stretch,
                                    minwidth=30)
        # The path column does NOT stretch.
        #
        # Stretching made it exactly as wide as the space left over, so the
        # columns never totalled more than the widget and the horizontal
        # scrollbar below had nothing to scroll to. A path longer than the
        # column was simply unreadable -- and these are BIDS paths inside a
        # OneDrive tree, so the part that identifies the file is at the end,
        # which is the part that got cut.
        #
        # _fit_path_column() then sizes it to the paths actually present.
        self._queue_tree.column("path", width=900, stretch=False, minwidth=200)

        q_vs = ttk.Scrollbar(tree_frame, orient="vertical",
                              command=self._queue_tree.yview)
        q_hs = ttk.Scrollbar(tree_frame, orient="horizontal",
                              command=self._queue_tree.xview)
        self._queue_tree.configure(yscrollcommand=q_vs.set,
                                   xscrollcommand=q_hs.set)
        self._queue_tree.grid(row=0, column=0, sticky="nsew")
        q_vs.grid(row=0, column=1, sticky="ns")
        q_hs.grid(row=1, column=0, sticky="ew")
        bind_horizontal_wheel(self._queue_tree)
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)

        for status, colour in STATUS_COLOURS.items():
            self._queue_tree.tag_configure(status, foreground=colour)

        self._queue_tree.bind("<Double-1>", self._queue_on_double_click)

        # Right-click context menu
        #
        # The labels carry what each one does to the analyst's own work,
        # because that is the only difference that matters at the moment of
        # choosing and none of the verbs implies it.
        _ctx = tk.Menu(self._queue_tree, tearoff=0)
        _ctx.add_command(label="Load & inspect  (keeps your marks)",
                         command=lambda: self._queue_on_double_click(None))
        _ctx.add_command(label="Mark as not started  (no changes yet)",
                         command=self._queue_mark_not_started)
        _ctx.add_command(label="🔄  Reset & reprocess from scratch…  "
                               "(discards your marks)",
                         command=self._queue_reset_file)
        _ctx.add_separator()
        _ctx.add_command(label="▲  Move up",   command=self._queue_move_up)
        _ctx.add_command(label="▼  Move down", command=self._queue_move_down)
        _ctx.add_separator()
        _ctx.add_command(label=f"⬆  Update selected to v{TOOL_VERSION}…  "
                               "(keeps your marks)",
                         command=self._queue_rerun_selected)
        _ctx.add_command(label=f"⬆  Update whole dataset to v{TOOL_VERSION}…  "
                               "(keeps your marks)",
                         command=self._queue_rerun_all)
        _ctx.add_separator()
        _ctx.add_command(label="✏️  Rename / audit filename…",
                         command=self._queue_rename_file)
        _ctx.add_separator()
        _ctx.add_command(label="Remove selected",
                         command=self._queue_remove_selected)
        _ctx.add_command(label="📋  View excluded files…",
                         command=self._queue_show_excluded)

        def _show_ctx(ev):
            iid = self._queue_tree.identify_row(ev.y)
            if iid:
                self._queue_tree.selection_set(iid)
            try:
                _ctx.tk_popup(ev.x_root, ev.y_root)
            finally:
                _ctx.grab_release()
        bind_context_menu(self._queue_tree, _show_ctx)

    # ═════════════════════════════════════════════════════════════════════════
    # Tab 1 — File Processing
    # ═════════════════════════════════════════════════════════════════════════

    def _build_processing_tab(self, parent):
        """Build the single-file loading + inspection tab."""

        # ── Active file info strip (read-only — files come from Dataset Setup) ─
        file_row = tk.Frame(parent, bg="#2b2b2b")
        file_row.pack(fill='x', padx=0, pady=(0, 0))
        tk.Label(file_row, text="  Active file:",
                 font=("TkDefaultFont", 9, "bold"),
                 bg="#2b2b2b", fg="#cccccc",
                 width=12, anchor='w').pack(side='left', pady=6)
        tk.Label(file_row, textvariable=self.file_path,
                 bg="#2b2b2b", fg="#aaaaaa",
                 font=("TkDefaultFont", 9), anchor='w').pack(
            side='left', fill='x', expand=True, padx=(0, 10), pady=6)
        tk.Label(file_row,
                 text="← Select files from the  Dataset Setup  tab",
                 bg="#2b2b2b", fg="#666666",
                 font=("TkDefaultFont", 8), anchor='e').pack(side='right', padx=10)

        ttk.Separator(parent, orient='horizontal').pack(fill='x', padx=10,
                                                        pady=(4, 4))

        # ── Settings panel ────────────────────────────────────────────────────
        settings = tk.LabelFrame(parent,
            text="Analysis Settings", padx=10, pady=8)
        settings.pack(fill='x', padx=10, pady=(0, 6))

        # Row 1: channel + marker source
        r1 = tk.Frame(settings)
        r1.pack(fill='x', pady=2)
        tk.Label(r1, text="Torque channel:", width=16, anchor='w').pack(side='left')
        self._channel_var = tk.StringVar(value="—")
        self._channel_dd  = ttk.Combobox(r1, textvariable=self._channel_var,
                                          state="disabled", width=20)
        self._channel_dd.pack(side='left', padx=(0, 20))

        tk.Label(r1, text="Marker source:", width=14, anchor='w').pack(side='left')
        self._source_var = tk.StringVar(value="—")
        self._source_dd  = ttk.Combobox(r1, textvariable=self._source_var,
                                         state="disabled", width=20)
        self._source_dd.pack(side='left')

        # Row 2: stim code selection
        r2 = tk.Frame(settings)
        r2.pack(fill='x', pady=2)
        tk.Label(r2, text="Stim codes:", width=16, anchor='w').pack(side='left')
        self._stim_codes_frame = tk.Frame(r2)
        self._stim_codes_frame.pack(side='left', fill='x')
        self._stim_code_vars: dict[str, tk.BooleanVar] = {}

        # Row 3: filter settings display + configure button
        r3 = tk.Frame(settings)
        r3.pack(fill='x', pady=2)
        tk.Label(r3, text="Filter:", width=16, anchor='w').pack(side='left')
        self._filter_lbl = tk.Label(
            r3,
            text=f"{filter_describe(self._last_filter_settings)}  (default)",
            fg="#333", anchor='w')
        self._filter_lbl.pack(side='left', padx=(0, 10))
        tk.Button(r3, text="Configure filter…",
                  command=self._configure_filter).pack(side='left')

        # Row 4: joint angle default + BIDS save path display
        r4 = tk.Frame(settings)
        r4.pack(fill='x', pady=2)
        tk.Label(r4, text="Default joint angle:", width=16, anchor='w').pack(side='left')
        self._default_angle_var = tk.StringVar(value="80deg")
        ttk.Entry(r4, textvariable=self._default_angle_var,
                  width=10).pack(side='left', padx=(0, 16))

        # BIDS save path — auto-parsed from filename, shown read-only; override available
        tk.Label(r4, text="Save path (auto):", anchor='w').pack(side='left')
        self._bids_path_var = tk.StringVar(value="derivatives/  (auto-detected from filename)")
        self._bids_path_lbl = tk.Label(r4, textvariable=self._bids_path_var,
                                        fg='#555', font=("TkDefaultFont", 8),
                                        anchor='w')
        self._bids_path_lbl.pack(side='left', padx=(4, 8))
        tk.Label(r4, text="Override:", fg='grey',
                 font=("TkDefaultFont", 8)).pack(side='left')
        self._sub_label_override = tk.StringVar(value="")
        ttk.Entry(r4, textvariable=self._sub_label_override, width=20,
                  ).pack(side='left', padx=(4, 0))
        tk.Label(r4, text="  (leave blank to use auto)",
                 fg="grey", font=("TkDefaultFont", 8)).pack(side='left')


        ttk.Separator(parent, orient='horizontal').pack(fill='x', padx=10,
                                                        pady=(4, 4))

        # ── Action bar — Open Inspector only ─────────────────────────────────
        action_bar = tk.Frame(parent)
        action_bar.pack(fill='x', padx=10, pady=6)

        self._open_inspector_btn = tk.Button(
            action_bar,
            text="🔍  Open Inspector",
            font=("TkDefaultFont", 11, "bold"),
            bg="#4caf50", fg="white", width=20,
            state="disabled",          # enabled only once file is ready
            command=self._open_inspector)
        self._open_inspector_btn.pack(side='left', padx=(0, 12))

        self._inspect_btn_state = tk.Label(
            action_bar,
            text="Select a file in Dataset Setup to begin",
            fg="#888", font=("TkDefaultFont", 9))
        self._inspect_btn_state.pack(side='left', padx=4)

        # ── Load progress bar (hidden until a file is loading) ────────────────
        prog_frame = tk.Frame(parent)
        prog_frame.pack(fill='x', padx=10, pady=(0, 4))

        self._load_progress_label = tk.Label(
            prog_frame, text="", fg="#555",
            font=("TkDefaultFont", 8), anchor='w')
        self._load_progress_label.pack(side='left', padx=(0, 8))

        style = ttk.Style()
        style.configure("Load.Horizontal.TProgressbar",
                        thickness=8,
                        troughcolor='#ddd',
                        background='#2196F3')
        self._load_progress = ttk.Progressbar(
            prog_frame,
            style="Load.Horizontal.TProgressbar",
            orient='horizontal',
            mode='determinate',
            length=400)
        self._load_progress.pack(side='left', fill='x', expand=True)
        # Hidden until loading starts
        prog_frame.pack_forget()
        self._load_progress_frame = prog_frame

        ttk.Separator(parent, orient='horizontal').pack(fill='x', padx=10,
                                                        pady=(6, 4))

        # ── Log panel ────────────────────────────────────────────────────────
        log_frame = tk.LabelFrame(parent, text="Log", padx=6, pady=4)
        log_frame.pack(fill='both', expand=True, padx=10, pady=(0, 8))

        self._log_text = tk.Text(log_frame, height=12, state='disabled',
                                 font=("Courier", 9), wrap='none',
                                 bg="#1e1e1e", fg="#d4d4d4")
        log_vs = ttk.Scrollbar(log_frame, orient='vertical',
                               command=self._log_text.yview)
        self._log_text.configure(yscrollcommand=log_vs.set)
        log_vs.pack(side='right', fill='y')
        self._log_text.pack(fill='both', expand=True)

        # ── Internal processing state ─────────────────────────────────────────
        self._loaded_fs:           float | None      = None
        self._loaded_channel_data: dict              = {}
        self._file_ready           = False

    # ═════════════════════════════════════════════════════════════════════════
    # Tab 2 — Results Summary
    # ═════════════════════════════════════════════════════════════════════════

    def _build_results_tab(self, parent):
        """Read back what has been exported and say whether it looks right.

        Deliberately NOT a second copy of the queue count and the processing
        log, which is what this tab used to be: both were already on other
        tabs. This reads the trials CSVs from disk, which is the only place
        the aggregate picture exists before Stage 2.
        """
        top = tk.Frame(parent)
        top.pack(fill='x', padx=12, pady=(12, 4))
        tk.Label(top, text="Exported Results",
                 font=("TkDefaultFont", 12, "bold")).pack(side='left')
        tk.Button(top, text="🔄  Rescan",
                  command=self._refresh_results_tab).pack(side='left', padx=12)
        tk.Button(top, text="💾  Export this summary…",
                  command=self._export_results_summary).pack(side='left')
        tk.Button(top, text="🔍  Write audit report…",
                  command=self._write_audit_report).pack(side='left', padx=(6, 0))

        tk.Label(parent, anchor='w', fg="#777", justify='left',
                 font=("TkDefaultFont", 8), wraplength=900,
                 text="Reads the trials CSVs already written to derivatives. "
                      "It reflects the settings each file was EXPORTED with, "
                      "not what today's settings would produce; "
                      "twitch_torque_export_log.csv records those per run."
                 ).pack(anchor='w', padx=12, pady=(0, 6))

        self._res_headline = tk.Label(
            parent, text="No exports found.", justify='left', anchor='w',
            font=("TkDefaultFont", 10))
        self._res_headline.pack(anchor='w', padx=12)

        panes = ttk.Notebook(parent)
        panes.pack(fill='both', expand=True, padx=12, pady=8)

        f_over = ttk.Frame(panes)
        f_files = ttk.Frame(panes)
        panes.add(f_over, text='  Overview  ')
        panes.add(f_files, text='  Per file  ')

        self._res_overview = tk.Text(
            f_over, wrap='word', padx=12, pady=10, relief='flat',
            background="#fcfcfc", font=("TkDefaultFont", 10))
        ovs = ttk.Scrollbar(f_over, orient='vertical',
                            command=self._res_overview.yview)
        self._res_overview.configure(yscrollcommand=ovs.set, state='disabled')
        ovs.pack(side='right', fill='y')
        self._res_overview.pack(fill='both', expand=True)
        for tag, kw in (('h', dict(font=("TkDefaultFont", 11, "bold"),
                                   spacing1=12, spacing3=4)),
                        ('good', dict(foreground="#2e7d32")),
                        ('warn', dict(foreground="#f0a500")),
                        ('bad', dict(foreground="#d9534f")),
                        ('dim', dict(foreground="#777"))):
            self._res_overview.tag_configure(tag, **kw)

        cols = ("file", "trials", "va", "mean_va", "mean_corr",
                "plateau", "flagged", "currency")
        self._res_tree = ttk.Treeview(f_files, columns=cols, show="headings")
        for c, t, w in (("file", "File", 380), ("trials", "Trials", 60),
                        ("va", "With VA", 70), ("mean_va", "Mean VA", 80),
                        ("mean_corr", "Mean corr.", 90),
                        ("plateau", "Med. plateau", 95),
                        ("flagged", "Flagged", 70),
                        ("currency", "Schema", 90)):
            self._res_tree.heading(c, text=t)
            self._res_tree.column(c, width=w, stretch=False, minwidth=40)
        fvs = ttk.Scrollbar(f_files, orient='vertical',
                            command=self._res_tree.yview)
        fhs = ttk.Scrollbar(f_files, orient='horizontal',
                            command=self._res_tree.xview)
        self._res_tree.configure(yscrollcommand=fvs.set, xscrollcommand=fhs.set)
        self._res_tree.grid(row=0, column=0, sticky="nsew")
        fvs.grid(row=0, column=1, sticky="ns")
        fhs.grid(row=1, column=0, sticky="ew")
        f_files.grid_rowconfigure(0, weight=1)
        f_files.grid_columnconfigure(0, weight=1)
        bind_horizontal_wheel(self._res_tree)
        self._res_tree.tag_configure('behind', foreground="#f0a500")
        self._res_tree.tag_configure('bad', foreground="#d9534f")

    def _scan_results(self):
        from . import results_summary as _rs
        from .exporter_va_v2 import EXT_COLUMN_ORDER, PLATEAU_MIN_RATIO
        from .exporter_va_v2 import derivatives_base
        root = self.derivatives_path.get()
        if not root:
            return None
        return _rs.scan(derivatives_base(root), EXT_COLUMN_ORDER,
                        plateau_threshold=PLATEAU_MIN_RATIO)

    def _refresh_results_tab(self):
        if not hasattr(self, '_res_headline'):
            return
        s = self._scan_results()
        self._res_tree.delete(*self._res_tree.get_children())
        txt = self._res_overview
        txt.config(state='normal')
        txt.delete('1.0', 'end')

        if s is None:
            self._res_headline.config(text="Derivatives folder not set.")
            txt.config(state='disabled')
            return
        if not s['files']:
            self._res_headline.config(
                text="No exported trials CSVs found yet. "
                     "Mark and finish a file first.")
            txt.config(state='disabled')
            return

        self._last_results_scan = s
        queued = self._dataset.n_total if self._dataset else 0
        self._res_headline.config(
            text=f"{s['n_files']} exported file(s)"
                 + (f" of {queued} queued" if queued else "")
                 + f"   ·   {s['n_trials']} trials")

        def line(t, tag=None):
            txt.insert('end', t + "\n", tag or ())

        # ── Schema currency ─────────────────────────────────────────────
        line("Schema currency", 'h')
        cur = s['currency']
        line(f"  current (all columns present) : {cur.get('current', 0)}",
             'good')
        if cur.get('behind'):
            line(f"  behind the current schema     : {cur['behind']}", 'warn')
            line("  Update those to the current version (right-click in the "
                 "queue) to add the missing columns.", 'dim')
        if cur.get('unreadable'):
            line(f"  unreadable                    : {cur['unreadable']}",
                 'bad')

        # ── Trial quality ───────────────────────────────────────────────
        line("Trial quality", 'h')
        q = s['quality']
        for k, tag in (('OK', 'good'), ('FLAG', 'warn'), ('INVALID', 'dim')):
            if q.get(k):
                pct = 100 * q[k] / s['n_trials'] if s['n_trials'] else 0
                line(f"  {k:<8}: {q[k]:>5}  ({pct:.0f}%)", tag)

        # ── Voluntary activation ────────────────────────────────────────
        line("Voluntary activation", 'h')
        va, vc = s['va'], s['va_corr']
        if not va:
            line("  No trial produced a VA value.", 'bad')
            line("  Every MVC needs a control twitch that passes the "
                 "pairing checks; see the warnings below.", 'dim')
        else:
            line(f"  trials with VA : {va['n']}")
            line(f"  uncorrected    : mean {va['mean']:.1f}%   "
                 f"range {va['lo']:.1f} to {va['hi']:.1f}%")
            if vc:
                line(f"  corrected      : mean {vc['mean']:.1f}%   "
                     f"range {vc['lo']:.1f} to {vc['hi']:.1f}%")
            d = s['va_divergence']
            if d is not None:
                tag = 'warn' if abs(d) >= 1.0 else 'dim'
                line(f"  correction adds {d:+.2f} percentage points on "
                     f"average", tag)
                if abs(d) >= 1.0:
                    line("  That is large enough to matter. Decide which "
                         "column is primary before looking at group "
                         "results.", 'warn')
            if va['lo'] < 0 or va['hi'] > 100:
                line("  Some VA values fall outside 0-100%. Check "
                     "VA_Warning in the CSVs.", 'bad')

        # ── Plateau ─────────────────────────────────────────────────────
        line("Plateau ratio", 'h')
        pl = s['plateau']
        if not pl:
            line("  Not recorded in these exports.", 'dim')
        else:
            line(f"  median {pl['median']:.3f}   "
                 f"range {pl['lo']:.3f} to {pl['hi']:.3f}")
            if s['n_below_threshold'] is not None:
                n, tot = s['n_below_threshold'], pl['n']
                pct = 100 * n / tot if tot else 0
                line(f"  below the {s['plateau_threshold']:.2f} threshold: "
                     f"{n} of {tot}  ({pct:.0f}%)",
                     'warn' if pct > 20 else 'dim')

        # ── Why trials were refused ─────────────────────────────────────
        line("VA warnings", 'h')
        if not s['warnings']:
            line("  None.", 'good')
        else:
            for reason, n in s['warnings'].most_common():
                line(f"  {n:>5}  {reason}", 'warn')

        # ── Audit: who, which version, what was checked ─────────────────
        self._audit_section(line)

        txt.config(state='disabled')

        # ── Per-file table ──────────────────────────────────────────────
        for f in s['files']:
            if f['error']:
                self._res_tree.insert(
                    "", "end", tags=('bad',),
                    values=(f['file'], "—", "—", "—", "—", "—", "—",
                            f['error'][:40]))
                continue
            tag = ('behind',) if f['currency'] == 'behind' else ()
            if f['n_va'] == 0:
                tag = ('bad',)
            self._res_tree.insert(
                "", "end", tags=tag,
                values=(f['file'], f['n_trials'], f['n_va'],
                        f"{f['va']['mean']:.1f}" if f['va'] else "—",
                        f"{f['va_corr']['mean']:.1f}" if f['va_corr'] else "—",
                        f"{f['plateau']['median']:.3f}" if f['plateau'] else "—",
                        f['quality'].get('FLAG', 0),
                        f['currency']))

    def _audit_rows(self, check_recording=False):
        from . import provenance as P
        from .exporter_va_v2 import EXT_COLUMN_ORDER
        root = self.derivatives_path.get()
        if not root:
            return [], ""
        return P.audit_study(root, EXT_COLUMN_ORDER,
                             check_recording=check_recording, write=False)[0], root

    def _audit_section(self, line):
        """Summary of the study audit for the Results tab."""
        from collections import Counter
        rows, _ = self._audit_rows()
        line("Analysis audit", 'h')
        if not rows:
            line("  Nothing exported yet.", 'dim')
            return
        vers = Counter(r['outputs_version'] for r in rows)
        line("  outputs by version: " + ",  ".join(
            f"v{v}: {n}" if v[0].isdigit() and 'earlier' not in v else f"{v}: {n}"
            for v, n in sorted(vers.items())))
        stale = sum(r['outputs_up_to_date'] != 'yes' for r in rows)
        if stale:
            line(f"  {stale} file(s) not up to date with v{TOOL_VERSION}. Right-click "
                 "in the queue: Update to the current version.", 'warn')
        who = Counter(r['analyst'] or 'not recorded' for r in rows)
        line("  analysts: " + ",  ".join(f"{a} ({n})" for a, n in who.most_common()))

        def _total(key):
            vals = [r[key] for r in rows]
            known = [v for v in vals if isinstance(v, int)]
            return sum(known), len(vals) - len(known)
        unc, unc_unknown = _total('marks_auto_unconfirmed')
        nv, nv_unknown = _total('trials_never_viewed')
        line(f"  auto-placed marks exported unconfirmed: {unc}",
             'warn' if unc else 'good')
        line(f"  trials exported without being viewed: {nv}",
             'warn' if nv else 'good')
        if unc_unknown or nv_unknown:
            line(f"  {max(unc_unknown, nv_unknown)} file(s) predate these checks "
                 "(exported before 1.2.0): not recorded.", 'dim')
        edited = [r['recording'] for r in rows
                  if r['trials_csv_edited_after_export'] == 'YES']
        if edited:
            line(f"  {len(edited)} trials CSV(s) changed after export, "
                 f"e.g. {edited[0]}", 'bad')
        changed = sum(bool(r['settings_changed_from_default']) for r in rows)
        if changed:
            line(f"  {changed} file(s) exported with settings changed from "
                 "the defaults (see the audit report).", 'warn')
        line("  'Write audit report…' saves one row per recording.", 'dim')

    def _write_audit_report(self):
        from . import provenance as P
        from .exporter_va_v2 import EXT_COLUMN_ORDER
        root = self.derivatives_path.get()
        if not root:
            messagebox.showinfo("No derivatives folder",
                                "Set the derivatives folder first.", parent=self.root)
            return
        check = messagebox.askyesno(
            "Write audit report",
            "Also check that each recording is unchanged since it was "
            "exported? This reads every recording in full (SHA-256), which "
            "takes a few seconds per file.",
            default="no", parent=self.root)
        self.root.config(cursor="watch")
        self.root.update()
        try:
            rows, path = P.audit_study(root, EXT_COLUMN_ORDER,
                                       check_recording=check, write=True)
        except Exception as exc:
            messagebox.showerror("Audit report failed", str(exc), parent=self.root)
            return
        finally:
            self.root.config(cursor="")
        if not rows:
            messagebox.showinfo("Audit report", "No exported trials CSVs found.",
                                parent=self.root)
            return
        self._log(f"🔍 Audit report: {len(rows)} recording(s) → {path}")
        messagebox.showinfo("Audit report written",
                            f"{len(rows)} recording(s).\n\n{path}", parent=self.root)

    def _export_results_summary(self):
        s = getattr(self, '_last_results_scan', None) or self._scan_results()
        if not s or not s['files']:
            messagebox.showinfo("Nothing to export",
                                "No exported results to summarise yet.",
                                parent=self.root)
            return
        p = filedialog.asksaveasfilename(
            parent=self.root, defaultextension='.txt',
            initialfile='twitch_torque_results_summary.txt',
            filetypes=[('Text', '*.txt')])
        if not p:
            return
        try:
            with open(p, 'w', encoding='utf-8') as fh:
                fh.write(self._res_overview.get('1.0', 'end'))
                fh.write("\n\nPER FILE\n")
                for f in s['files']:
                    fh.write(f"\n{f['file']}\n")
                    fh.write(f"  trials {f['n_trials']}, with VA {f['n_va']}, "
                             f"schema {f['currency']}\n")
                    if f['missing']:
                        fh.write(f"  missing columns: "
                                 f"{', '.join(f['missing'])}\n")
            self._log(f"💾 Results summary exported → {os.path.basename(p)}")
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc), parent=self.root)

    # ═════════════════════════════════════════════════════════════════════════
    # Logging helpers
    # ═════════════════════════════════════════════════════════════════════════

    def _log(self, msg: str):
        ts  = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}]  {msg}\n"
        self._log_text.config(state='normal')
        self._log_text.insert('end', line)
        self._log_text.see('end')
        self._log_text.config(state='disabled')

        # The Results tab used to mirror this log, which made it a second
        # copy of the processing tab. It now reads the exported CSVs
        # instead, so there is nothing to mirror to.

    # ═════════════════════════════════════════════════════════════════════════
    # Derivatives status bar
    # ═════════════════════════════════════════════════════════════════════════

    def _update_deriv_status_bar(self):
        d = self.derivatives_path.get()
        if d:
            self._deriv_bar.config(
                text=f"✅  Derivatives → {d}",
                bg="#5cb85c")
        else:
            self._deriv_bar.config(
                text="⚠  Derivatives folder not set — File → Set Derivatives Folder",
                bg="#d9534f")

    # ═════════════════════════════════════════════════════════════════════════
    # Folder / file browsing
    # ═════════════════════════════════════════════════════════════════════════

    def _open_study_folder(self):
        folder = filedialog.askdirectory(title="Select study root folder")
        if not folder:
            return
        raw_candidate = os.path.join(folder, "rawdata")
        if os.path.isdir(raw_candidate):
            self._rawdata_path.set(raw_candidate)
            study_root = folder
        else:
            self._rawdata_path.set(folder)
            study_root = str(pathlib.Path(folder).parent)

        deriv_candidate = str(pathlib.Path(study_root) / "derivatives")
        self.derivatives_path.set(deriv_candidate)
        os.makedirs(deriv_candidate, exist_ok=True)
        self._update_deriv_status_bar()
        self._dataset = self._load_dataset(deriv_candidate)
        self._log(f"📂 Study root: {folder}")
        self._log(f"📁 Derivatives: {deriv_candidate}")
        self._queue_refresh_from_raw()

    def _browse_raw_folder(self):
        folder = filedialog.askdirectory(title="Select raw data folder")
        if not folder:
            return
        self._rawdata_path.set(folder)
        parent = str(pathlib.Path(folder).parent)
        deriv  = str(pathlib.Path(parent) / "derivatives")
        self.derivatives_path.set(deriv)
        os.makedirs(deriv, exist_ok=True)
        self._update_deriv_status_bar()
        self._dataset = self._load_dataset(deriv)
        self._queue_refresh_from_raw()

    def _browse_derivatives_folder(self):
        folder = filedialog.askdirectory(title="Select derivatives folder")
        if not folder:
            return
        self.derivatives_path.set(folder)
        os.makedirs(folder, exist_ok=True)
        self._update_deriv_status_bar()
        self._dataset = self._load_dataset(folder)
        self._queue_refresh()

    def _browse_add_files(self):
        paths = filedialog.askopenfilenames(
            title="Add file(s) to queue",
            filetypes=[("Spike2 text", "*.txt"), ("All files", "*.*")])
        if not paths:
            return
        ds = self._get_or_create_dataset()
        # Naming specific files is a deliberate act, so it overrides a
        # previous removal. The exclusion is CLEARED rather than ignored,
        # or the file would sit in both lists and reappear as a conflict.
        revived = 0
        for p in paths:
            if ds.is_excluded(p):
                ds.unexclude(p)
                revived += 1
            ds.add_file(p)
        ds.save()
        if revived:
            self._log(f"↩  {revived} file(s) were previously removed and "
                      f"have been restored to the queue")
        self._queue_refresh()

    def _browse_add_folder(self):
        folder = filedialog.askdirectory(title="Add all .txt files from folder")
        if not folder:
            return
        ds = self._get_or_create_dataset()
        # A folder sweep is not a deliberate choice about any one file, so
        # removed files stay removed. This is what silently resurrected
        # them before.
        added = skipped = 0
        for root_dir, _, files in os.walk(folder):
            for fn in sorted(files):
                if fn.lower().endswith(".txt"):
                    full = os.path.join(root_dir, fn)
                    if ds.is_excluded(full):
                        skipped += 1
                        continue
                    ds.add_file(full)
                    added += 1
        ds.save()
        msg = f"➕ Added {added} file(s)"
        if skipped:
            msg += (f"; skipped {skipped} previously removed "
                    f"(View excluded files… to restore)")
        self._log(msg)
        self._queue_refresh()

    # ═════════════════════════════════════════════════════════════════════════
    # Dataset queue management
    # ═════════════════════════════════════════════════════════════════════════

    def _load_dataset(self, deriv: str) -> DatasetSession:
        """Load the dataset and repair any queued-yet-excluded entries.

        Older versions appended on Add file(s)/Add folder without consulting
        the exclusion list, so existing datasets can hold files in both. The
        repair happens on load and is saved, so it is a one-off, and it is
        logged rather than silent because it changes what is in the queue.
        """
        ds = DatasetSession.load_or_create(deriv)
        if ds.load_warning:
            self._log(f"❌ {ds.load_warning}")
            messagebox.showerror("Queue file unreadable", ds.load_warning,
                                 parent=self.root)
        self._load_study_settings(deriv)
        dropped = ds.reconcile_exclusions()
        if dropped:
            ds.save()
            self._log(f"🧹 Removed {len(dropped)} file(s) that were queued "
                      f"despite having been excluded "
                      f"(View excluded files… to restore any)")
        return ds

    def _load_study_settings(self, deriv: str):
        """Apply the settings saved for this study (Settings tab, Save).

        Saved beside the study but never read back before 1.2.0, so a study
        that changed a threshold was analysed on the defaults after every
        restart. Logged in full, because it changes analysis settings.
        """
        try:
            res = app_settings.load(deriv)
        except app_settings.SettingsError as exc:
            self._log(f"❌ Study settings not loaded: {exc}")
            messagebox.showerror(
                "Study settings not loaded",
                f"{exc}\n\nThe analysis will use the settings currently in "
                "force. Check them in the Settings tab before exporting.",
                parent=self.root)
            return
        if res is None:
            return
        changed, problems = res
        if changed:
            self._log("⚙  Study settings loaded: " + ", ".join(
                f"{app_settings.BY_KEY[k].label} = {v}" for k, v in changed.items()))
        else:
            self._log("⚙  Study settings loaded: all defaults")
        if problems:
            self._log("⚠️  Some saved settings were not applied: " + "; ".join(problems))
            messagebox.showwarning("Some study settings not applied",
                                   "\n".join(problems), parent=self.root)

    def _dataset_save_failed(self, msg: str):
        """DatasetSession.on_error: a queue save failed. Shown once per
        distinct message, logged every time."""
        self._log(f"❌ Queue not saved: {msg}")
        seen = getattr(self, "_dataset_errors_shown", set())
        if msg not in seen:
            seen.add(msg)
            self._dataset_errors_shown = seen
            messagebox.showerror("Queue not saved",
                                 f"{msg}\n\nProgress shown in the queue may be "
                                 "lost when the app closes.", parent=self.root)

    def _get_or_create_dataset(self) -> DatasetSession:
        if self._dataset is None:
            deriv = self.derivatives_path.get() or os.path.expanduser("~")
            self._dataset = self._load_dataset(deriv)
        return self._dataset

    def _fit_path_column(self):
        """Widen the Path column to the longest path actually in the queue.

        A fixed width is a guess, and the guess is wrong in both directions:
        too narrow and the end of the path -- the part that identifies the
        file -- is unreadable however far you scroll, because there is
        nothing further to scroll to; too wide and the scrollbar's thumb
        shrinks for no reason. Measuring the strings that are there gets it
        right for the study in front of the analyst rather than for an
        imagined one.

        Measured in the widget's own font, because a path of a given
        character count is a different number of pixels on every machine.
        """
        tree = getattr(self, "_queue_tree", None)
        if tree is None:
            return
        try:
            import tkinter.font as _tkfont
            style = ttk.Style()
            font_spec = style.lookup("Treeview", "font") or "TkDefaultFont"
            fnt = _tkfont.nametofont(font_spec) if isinstance(font_spec, str) \
                else _tkfont.Font(font=font_spec)
            widest = max(
                (fnt.measure(tree.set(iid, "path"))
                 for iid in tree.get_children()),
                default=0)
            if widest:
                # Padding for the cell borders, and a floor so an empty or
                # very shallow queue does not collapse the column.
                tree.column("path", width=max(300, widest + 24))
        except Exception:
            # Font metrics are a nicety. If Tk will not give them up, the
            # fixed 900 px default is still perfectly usable.
            pass

    def _queue_filter_clear(self):
        """Reset every filter control.

        One button, because clearing three separately leaves rows hidden by
        whichever one was forgotten, and a queue that is silently hiding
        files is worse than one that is not filtered at all.
        """
        self._qf_status.set(QUEUE_FILTER_ALL)
        self._qf_type.set(QUEUE_FILTER_ALL)
        self._qf_text.set("")

    def _queue_row_visible(self, fe, status_label, filetype_str) -> bool:
        """AND of the three filters. Absent controls mean no filtering."""
        want_status = getattr(self, "_qf_status", None)
        if want_status is not None:
            w = want_status.get()
            if w and w != QUEUE_FILTER_ALL and w != status_label:
                return False

        want_type = getattr(self, "_qf_type", None)
        if want_type is not None:
            w = want_type.get()
            if w and w != QUEUE_FILTER_ALL and w != filetype_str:
                return False

        want_text = getattr(self, "_qf_text", None)
        if want_text is not None:
            q = want_text.get().strip().lower()
            # Matched against the whole path, so a subject or session folder
            # name finds its files even when the basename does not carry it.
            if q and q not in fe.path.lower():
                return False

        return True

    def _queue_refresh(self):
        if not hasattr(self, '_queue_tree'):
            return
        tree = self._queue_tree
        tree.delete(*tree.get_children())

        ds = self._dataset
        if ds is None or not ds.files:
            self._queue_progress_var.set("No files loaded")
            if hasattr(self, "_qf_count_var"):
                self._qf_count_var.set("")
            return

        # Type dropdown offers only the extensions actually present, so it
        # never lists a format this study does not contain.
        if hasattr(self, "_qf_type_dd"):
            exts = sorted({(os.path.splitext(f.path)[1].lstrip('.').upper()
                            or "—") for f in ds.files})
            self._qf_type_dd.configure(values=[QUEUE_FILTER_ALL] + exts)
            if self._qf_type.get() not in [QUEUE_FILTER_ALL] + exts:
                self._qf_type.set(QUEUE_FILTER_ALL)

        n_shown = 0

        for fe in ds.files:
            status_label = STATUS_LABELS.get(fe.status, fe.status)
            last = (fe.last_processed[:16].replace("T", " ")
                    if fe.last_processed else "—")
            codes_str = ", ".join(fe.stim_codes) if fe.stim_codes else "—"
            try:
                sz = os.path.getsize(fe.path)
                if sz >= 1_073_741_824:
                    size_str = f"{sz/1_073_741_824:.1f} GB"
                elif sz >= 1_048_576:
                    size_str = f"{sz/1_048_576:.1f} MB"
                else:
                    size_str = f"{sz/1024:.0f} KB"
            except Exception:
                sz       = -1
                size_str = "—"

            # Source file modification time, so a file edited after it was
            # processed is visible next to "Last processed" rather than only
            # inferable from the Stale status.
            try:
                mod_str = datetime.datetime.fromtimestamp(
                    os.path.getmtime(fe.path)).strftime("%Y-%m-%d %H:%M")
            except Exception:
                mod_str = "—"

            # File type from extension
            ext = os.path.splitext(fe.path)[1].lower()
            filetype_str = ext.lstrip('.').upper() if ext else "—"

            # Parse BIDS fields from filename
            bn    = fe.basename
            _sub  = next((re.sub(r'^sub-', '', p) for p in bn.split('_') if p.startswith('sub-')), "—")
            _ses  = next((re.sub(r'^ses-', '', p) for p in bn.split('_') if p.startswith('ses-')), "—")
            _limb = next((p.split('-', 1)[1] for p in bn.split('_') if p.startswith('limb-')), "—")

            # Tags: status colour tag + hidden raw-byte tag for numeric size sort
            row_tags = (fe.status, f"_bytes_{sz}")

            if not self._queue_row_visible(fe, status_label, filetype_str):
                continue
            n_shown += 1

            tree.insert("", "end", iid=fe.id,
                        values=(status_label, _sub, _ses, _limb,
                                fe.label or fe.basename, codes_str,
                                fe.torque_channel or "—",
                                last, filetype_str, size_str, mod_str,
                                fe.path),
                        tags=row_tags)

        self._fit_path_column()

        # Says so when rows are hidden. A filtered queue that looks like the
        # whole queue is how a file gets forgotten.
        if hasattr(self, "_qf_count_var"):
            total = ds.n_total
            self._qf_count_var.set(
                f"showing {n_shown} of {total}" if n_shown != total else "")

        n_done  = ds.n_complete
        n_total = ds.n_total
        self._queue_progress_var.set(
            f"{n_done} / {n_total} files complete"
            + ("  — ✅ All done!" if n_done == n_total and n_total > 0 else ""))

    def _queue_refresh_from_raw(self):
        raw = self._rawdata_path.get()
        if not raw or not os.path.isdir(raw):
            self._queue_refresh()
            return
        ds = self._get_or_create_dataset()
        _DATA_EXTS = (".txt", ".smr")
        for root_dir, _, files in os.walk(raw):
            for fn in sorted(files):
                if fn.lower().endswith(_DATA_EXTS):
                    full = os.path.join(root_dir, fn)
                    # Compared by canonical key, so a rawdata root that
                    # differs only in case or slash direction from the one
                    # the exclusion was recorded against still matches.
                    if not ds.is_excluded(full):
                        ds.add_file(full)
        ds.save()
        self._queue_refresh()

    def _queue_remove_selected(self):
        sel = self._queue_tree.selection()
        if not sel:
            return
        ds = self._get_or_create_dataset()
        for iid in sel:
            fe = ds.get_by_id(iid)
            if fe:
                ds.exclude(fe.path)
            ds.remove_file(iid)
        ds.save()
        self._queue_refresh()

    def _check_batch_readiness(self):
        """Say, before any marking, which queued files cannot be analysed
        with the current channel and stim-code defaults.

        Reads channel names and event codes only, never the waveforms, so a
        few hundred files take seconds rather than minutes.
        """
        sel = self._queue_tree.selection()
        ds = self._get_or_create_dataset()
        entries = ([ds.get_by_id(i) for i in sel] if sel else list(ds.files))
        entries = [e for e in entries if e is not None]
        if not entries:
            messagebox.showinfo("Nothing to check", "The queue is empty.",
                                parent=self.root)
            return

        scope = f"{len(entries)} selected" if sel else f"all {len(entries)}"
        if not messagebox.askyesno(
                "Check batch readiness?",
                f"Check {scope} queued file(s) against:\n\n"
                f"    torque channel : "
                f"{batch_defaults.PREFERRED_TORQUE_CHANNEL}\n"
                f"    stim codes     : "
                f"{', '.join(batch_defaults.wanted_codes())}\n\n"
                f"Nothing is modified. Continue?",
                default="yes", parent=self.root):
            return

        win = tk.Toplevel(self.root)
        win.title("Checking…")
        win.transient(self.root)
        win.grab_set()
        win.geometry("560x110")
        lbl = tk.Label(win, text="Starting…", anchor="w", fg="#333")
        lbl.pack(fill="x", padx=14, pady=(14, 4))
        bar = ttk.Progressbar(win, orient="horizontal", mode="determinate",
                              maximum=len(entries), length=520)
        bar.pack(fill="x", padx=14, pady=(0, 12))

        recs = []
        for i, fe in enumerate(entries):
            lbl.config(text=fe.basename[:80])
            bar["value"] = i
            try:
                win.update()
            except tk.TclError:
                break
            rec = batch_defaults.inspect_file(fe.path)
            rec["problems"] = batch_defaults.problems(rec)
            recs.append(rec)
        try:
            win.destroy()
        except tk.TclError:
            pass

        self._show_readiness_report(recs)

    def _show_readiness_report(self, recs):
        ready = [r for r in recs if not r["problems"]]
        bad = [r for r in recs if r["problems"]]

        win = tk.Toplevel(self.root)
        win.title("Batch readiness")
        win.transient(self.root)
        win.geometry("1040x520")

        tk.Label(win, anchor="w", font=("TkDefaultFont", 10, "bold"),
                 text=f"{len(ready)} ready   ·   {len(bad)} need attention"
                 ).pack(anchor="w", padx=12, pady=(12, 2))
        tk.Label(win, anchor="w", fg="#777", justify="left", wraplength=1000,
                 font=("TkDefaultFont", 9),
                 text=f"Checked against torque channel "
                      f"'{batch_defaults.PREFERRED_TORQUE_CHANNEL}' and stim "
                      f"codes {', '.join(batch_defaults.wanted_codes())}. "
                      f"A file missing the preferred channel still loads, "
                      f"using its first channel, which is why it is flagged "
                      f"rather than skipped."
                 ).pack(anchor="w", padx=12, pady=(0, 6))

        frm = tk.Frame(win)
        frm.pack(fill="both", expand=True, padx=12, pady=4)
        cols = ("file", "channel", "codes", "issues")
        tv = ttk.Treeview(frm, columns=cols, show="headings")
        for c, t, w in (("file", "File", 340), ("channel", "Torque channel", 130),
                        ("codes", "Codes present", 160),
                        ("issues", "Issues", 420)):
            tv.heading(c, text=t)
            tv.column(c, width=w, stretch=False, minwidth=60)
        vs = ttk.Scrollbar(frm, orient="vertical", command=tv.yview)
        hs = ttk.Scrollbar(frm, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        tv.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        frm.grid_rowconfigure(0, weight=1)
        frm.grid_columnconfigure(0, weight=1)
        bind_horizontal_wheel(tv)
        tv.tag_configure("bad", foreground="#d9534f")
        tv.tag_configure("ok", foreground="#2e7d32")

        # Problems first: those are the files that need a person.
        for r in sorted(recs, key=lambda x: (not x["problems"], x["file"])):
            tv.insert("", "end", tags=("bad",) if r["problems"] else ("ok",),
                      values=(r["file"],
                              r.get("channel") or "—",
                              ", ".join(r.get("codes") or []) or "—",
                              "; ".join(r["problems"]) or "ready"))

        def _copy():
            lines = [f"{r['file']}\t{r.get('channel')}\t"
                     f"{','.join(r.get('codes') or [])}\t"
                     f"{'; '.join(r['problems'])}" for r in recs]
            win.clipboard_clear()
            win.clipboard_append("\n".join(lines))

        row = tk.Frame(win)
        row.pack(pady=8)
        tk.Button(row, text="Copy report", command=_copy, width=14
                  ).pack(side="left", padx=6)
        tk.Button(row, text="Close", command=win.destroy, width=10
                  ).pack(side="left", padx=6)

        self._log(f"🔎 Batch readiness: {len(ready)} ready, "
                  f"{len(bad)} need attention")

    def _queue_reorder(self, direction: str):
        """Move the selected entry one place up or down the queue."""
        sel = self._queue_tree.selection()
        if not sel or not self._dataset:
            return
        iid = sel[0]
        moved = (self._dataset.move_up(iid) if direction == "up"
                 else self._dataset.move_down(iid))
        if moved:
            self._dataset.save()
            self._queue_refresh()
            self._queue_tree.selection_set(iid)
            self._queue_tree.see(iid)

    def _queue_move_up(self):
        self._queue_reorder("up")

    def _queue_move_down(self):
        self._queue_reorder("down")

    def _queue_reset_file(self):
        """Discard the saved marks for the selected file(s) and start over.

        Confirmed first, and the confirmation names what is lost, because
        this is the only queue action that destroys work: every other one
        keeps the session JSON and just changes how the entry is labelled.
        """
        sel = self._queue_tree.selection()
        if not sel:
            return
        ds = self._get_or_create_dataset()

        names = [fe.basename for fe in (ds.get_by_id(i) for i in sel) if fe]
        if not names:
            return
        shown = "\n".join(f"  • {n}" for n in names[:10])
        if len(names) > 10:
            shown += f"\n  … and {len(names) - 10} more"
        if not messagebox.askyesno(
                "Reset and reprocess from scratch?",
                f"This discards the saved onset/offset marks, MVC marks, "
                f"joint angles and invalid-trial flags for:\n\n{shown}\n\n"
                f"The next load will start from a blank inspector.\n\n"
                f"Exported CSVs and figures are NOT deleted, and the session "
                f"JSON is left on disk, but the queue will no longer point "
                f"at it.\n\nContinue?",
                default="no", icon="warning", parent=self.root):
            return

        n = 0
        for iid in sel:
            if ds.reset_file(iid):
                n += 1
        ds.save()
        self._queue_refresh()
        self._log(f"🔄  Reset {n} file(s) to 'not started'")

    def _queue_mark_not_started(self):
        sel = self._queue_tree.selection()
        ds  = self._get_or_create_dataset()
        for iid in sel:
            fe = ds.get_by_id(iid)
            if fe:
                fe.status         = STATUS_NOT_STARTED
                fe.last_processed = None
        ds.save()
        self._queue_refresh()

    # ─────────────────────────────────────────────────────────────────────────
    # Re-run from saved sessions
    # ─────────────────────────────────────────────────────────────────────────

    def _queue_rerun_selected(self):
        """Re-run the selected queue entries from their saved sessions."""
        sel = self._queue_tree.selection()
        if not sel:
            return
        ds = self._get_or_create_dataset()
        pairs, missing = [], []
        for iid in sel:
            fe = ds.get_by_id(iid)
            if fe is None:
                continue
            if fe.derivatives_json and os.path.isfile(fe.derivatives_json):
                pairs.append((fe.id, fe.derivatives_json))
            else:
                missing.append(fe.basename)
        if missing:
            self._log(f"⚠️  {len(missing)} selected file(s) have no saved "
                      f"session and were skipped")
        if not pairs:
            messagebox.showinfo(
                "Nothing to re-run",
                "None of the selected files has a saved session.\n\n"
                "A file must have been analysed and saved at least once "
                "before it can be re-run.",
                parent=self.root)
            return
        self._run_sessions(pairs)

    def _queue_rerun_all(self):
        """Re-run every saved session found under the derivatives root."""
        from .reprocess_runner import find_sessions
        root = self.derivatives_path.get()
        if not root or not os.path.isdir(root):
            messagebox.showerror("No derivatives folder",
                                 "Set the derivatives folder first.",
                                 parent=self.root)
            return
        found = find_sessions(root)
        if not found:
            messagebox.showinfo("Nothing to re-run",
                                f"No saved sessions found under:\n{root}",
                                parent=self.root)
            return
        ds = self._get_or_create_dataset()
        by_json = {os.path.normpath(fe.derivatives_json): fe.id
                   for fe in ds.files if fe.derivatives_json}
        pairs = [(by_json.get(os.path.normpath(p)), p) for p in found]
        self._run_sessions(pairs)

    def _run_sessions(self, pairs):
        """Confirm, run, then report. *pairs* is [(file_entry_id|None, json)].

        Runs on the Tk thread with an explicit update() per file rather than
        in a worker. The work is numpy and disk, one file at a time, and a
        worker would need the exporter to be thread-safe to be worth it.
        The window stays repainted because progress is pumped between files.
        """
        from .reprocess_runner import run_one, summarise
        from . import reprocess as rp

        from collections import Counter
        from . import provenance as P
        n = len(pairs)
        vers = Counter()
        for _fid, jp in pairs:
            try:
                with open(jp, encoding="utf-8") as fh:
                    vers[P.session_version(json.load(fh))] += 1
            except (OSError, ValueError):
                vers["unreadable"] += 1
        made_by = "\n".join(f"   {c} saved by {v if not v[0].isdigit() or 'earlier' in v else 'v' + v}"
                            for v, c in sorted(vers.items()))
        if not messagebox.askyesno(
                f"Update to v{TOOL_VERSION}?",
                f"Update {n} file(s) to v{TOOL_VERSION}:\n{made_by}\n\n"
                f"Each is re-analysed from the marks already saved, which "
                f"are not changed or discarded. Its trials CSV, summaries "
                f"and provenance record are rewritten with this version's "
                f"metrics, and an 'updated' entry is added to the session's "
                f"history.\n\nContinue?",
                default="no", parent=self.root):
            return
        save_pngs = messagebox.askyesno(
            "Figures",
            "Regenerate the figures too? (One MVC and one twitch PNG per "
            "trial: slower, but figures then match the new numbers.)",
            parent=self.root)

        win = tk.Toplevel(self.root)
        win.title("Updating…")
        win.transient(self.root)
        win.grab_set()
        win.geometry("560x120")
        lbl = tk.Label(win, text="Starting…", anchor="w", fg="#333")
        lbl.pack(fill="x", padx=14, pady=(14, 4))
        bar = ttk.Progressbar(win, orient="horizontal", mode="determinate",
                              maximum=n, length=520)
        bar.pack(fill="x", padx=14)
        count = tk.Label(win, text="", anchor="w", fg="#777",
                         font=("TkDefaultFont", 8))
        count.pack(fill="x", padx=14, pady=(4, 10))

        results, ds = [], self._get_or_create_dataset()
        for i, (fid, jpath) in enumerate(pairs):
            lbl.config(text=os.path.basename(jpath)[:80])
            count.config(text=f"{i + 1} of {n}")
            bar["value"] = i
            try:
                win.update()
            except tk.TclError:
                break                      # dialog closed mid-run
            rec = run_one(jpath, derivatives_root=self.derivatives_path.get(),
                          save_pngs=save_pngs)
            rec["fid"] = fid
            results.append(rec)

            if rec["status"] in (rp.OK, rp.REPAIRED) and fid:
                fe = ds.get_by_id(fid)
                if fe:
                    fe.mark_complete()
        ds.save()
        try:
            win.destroy()
        except tk.TclError:
            pass

        self._queue_refresh()
        counts = summarise(results)
        self._log(f"⬆  Updated {len(results)} file(s) to v{TOOL_VERSION}: "
                  f"{counts.get(rp.OK, 0)} ok, "
                  f"{counts.get(rp.REPAIRED, 0)} repaired, "
                  f"{counts.get(rp.SKIP, 0)} skipped")
        self._show_rerun_report(results, counts)

    def _show_rerun_report(self, results, counts):
        """List what ran, what was repaired, and what was refused and why.

        The skipped rows are the point of this dialog. A batch that reports
        only its successes hides exactly the files that still need a person.
        """
        from . import reprocess as rp

        win = tk.Toplevel(self.root)
        win.title("Update report")
        win.transient(self.root)
        win.geometry("1000x480")

        tk.Label(win, anchor="w", fg="#333", font=("TkDefaultFont", 10, "bold"),
                 text=(f"{counts.get(rp.OK, 0)} updated   ·   "
                       f"{counts.get(rp.REPAIRED, 0)} repaired   ·   "
                       f"{counts.get(rp.SKIP, 0)} skipped")
                 ).pack(anchor="w", padx=12, pady=(12, 2))
        tk.Label(win, anchor="w", fg="#777", font=("TkDefaultFont", 9),
                 text=("Repaired means the file ran, but a path or channel "
                       "name had to be corrected first. Skipped files were "
                       "left untouched.")
                 ).pack(anchor="w", padx=12, pady=(0, 6))

        frm = tk.Frame(win)
        frm.pack(fill="both", expand=True, padx=12, pady=4)
        cols = ("status", "file", "from", "trials", "notes")
        tv = ttk.Treeview(frm, columns=cols, show="headings", height=16)
        for c, t, w in [("status", "Result", 90), ("file", "Session", 330),
                        ("from", "From version", 110),
                        ("trials", "Trials", 60), ("notes", "Notes", 560)]:
            tv.heading(c, text=t)
            tv.column(c, width=w, stretch=False, minwidth=40)
        vs = ttk.Scrollbar(frm, orient="vertical", command=tv.yview)
        hs = ttk.Scrollbar(frm, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        tv.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        frm.grid_rowconfigure(0, weight=1)
        frm.grid_columnconfigure(0, weight=1)
        bind_horizontal_wheel(tv)

        tv.tag_configure(rp.OK,       foreground="#5cb85c")
        tv.tag_configure(rp.REPAIRED, foreground="#f0a500")
        tv.tag_configure(rp.SKIP,     foreground="#d9534f")

        # Skipped first: those are the ones that still need a person.
        order = {rp.SKIP: 0, rp.REPAIRED: 1, rp.OK: 2}
        for r in sorted(results, key=lambda x: order.get(x["status"], 9)):
            tv.insert("", "end", tags=(r["status"],), values=(
                r["status"], os.path.basename(r["json"]),
                r.get("from_version", "") or "—",
                r.get("n_trials", "—"), "; ".join(r["notes"]) or "—"))

        def _copy():
            lines = [f"{r['status']}\t{r['json']}\t{'; '.join(r['notes'])}"
                     for r in results]
            win.clipboard_clear()
            win.clipboard_append("\n".join(lines))

        row = tk.Frame(win)
        row.pack(pady=8)
        tk.Button(row, text="Copy report", command=_copy, width=14
                  ).pack(side="left", padx=6)
        tk.Button(row, text="Close", command=win.destroy, width=10
                  ).pack(side="left", padx=6)

    def _queue_show_excluded(self):
        """
        Open a dialog listing all excluded file paths.
        The user can select one or more and click 'Re-add to queue'.
        """
        ds = self._get_or_create_dataset()
        excluded = sorted(ds.excluded_paths)

        win = tk.Toplevel(self.root)
        win.title("Excluded files")
        win.transient(self.root)
        win.grab_set()
        win.geometry("820x400")

        tk.Label(win,
                 text="Files removed from the queue.  "
                      "Select one or more and click Re-add to restore them.",
                 fg="#555", font=("TkDefaultFont", 9)
                 ).pack(anchor="w", padx=10, pady=(8, 2))

        frm = tk.Frame(win)
        frm.pack(fill="both", expand=True, padx=10, pady=4)

        cols = ("path", "exists")
        tree = ttk.Treeview(frm, columns=cols, show="headings",
                             selectmode="extended", height=12)
        tree.heading("path",   text="File path")
        tree.heading("exists", text="On disk?")
        tree.column("path",   width=680, stretch=True)
        tree.column("exists", width=80,  stretch=False, anchor="center")

        vs = ttk.Scrollbar(frm, orient="vertical",   command=tree.yview)
        hs = ttk.Scrollbar(frm, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        frm.grid_rowconfigure(0, weight=1)
        frm.grid_columnconfigure(0, weight=1)

        tree.tag_configure("missing", foreground="#d9534f")

        for p in excluded:
            on_disk = "✅" if os.path.isfile(p) else "❌ missing"
            tag     = () if os.path.isfile(p) else ("missing",)
            tree.insert("", "end", values=(p, on_disk), tags=tag)

        if not excluded:
            tree.insert("", "end", values=("(no excluded files)", ""))

        def _readd():
            sel = tree.selection()
            if not sel:
                messagebox.showinfo("Nothing selected",
                                    "Select at least one file to re-add.",
                                    parent=win)
                return
            re_added = 0
            for iid in sel:
                p = tree.set(iid, "path")
                if p and p != "(no excluded files)":
                    ds.unexclude(p)
                    ds.add_file(p)
                    tree.delete(iid)
                    re_added += 1
            if re_added:
                ds.save()
                self._queue_refresh()
                messagebox.showinfo("Done",
                                    f"{re_added} file(s) returned to the queue.",
                                    parent=win)

        def _clear_missing():
            """Remove entries that no longer exist on disk from excluded list."""
            gone = [p for p in list(ds.excluded_paths)
                    if not os.path.isfile(p)]
            if not gone:
                messagebox.showinfo("Nothing to clear",
                                    "All excluded files still exist on disk.",
                                    parent=win)
                return
            if messagebox.askyesno(
                    "Clear missing?",
                    f"Permanently remove {len(gone)} missing path(s) "
                    "from the exclusion list?",
                    parent=win):
                for p in gone:
                    ds.excluded_paths.discard(p)
                ds.save()
                win.destroy()
                self._queue_show_excluded()   # reopen refreshed

        btn_bar = tk.Frame(win)
        btn_bar.pack(fill="x", padx=10, pady=(0, 8))
        tk.Button(btn_bar, text="Re-add selected to queue",
                  bg="#4caf50", fg="white",
                  command=_readd).pack(side="left", padx=(0, 8))
        tk.Button(btn_bar, text="Clear missing entries",
                  command=_clear_missing).pack(side="left", padx=(0, 8))
        tk.Button(btn_bar, text="Close",
                  command=win.destroy).pack(side="right")

        tk.Label(win,
                 text=f"{len(excluded)} excluded file(s) total",
                 fg="grey", font=("TkDefaultFont", 8)
                 ).pack(anchor="e", padx=10, pady=(0, 4))

    # ─────────────────────────────────────────────────────────────────────────
    # Filename rename / BIDS audit
    # ─────────────────────────────────────────────────────────────────────────

    # Expected BIDS filename entity pattern for this tool:
    #   sub-<label>[_ses-<label>][_limb-<label>][_task-<label>][_run-<index>]
    #   followed by a date or other suffix, ending in .txt
    _BIDS_ENTITIES = re.compile(
        r'^'
        r'(?P<sub>sub-[A-Za-z0-9]+)'
        r'(?:_(?P<ses>ses-[A-Za-z0-9]+))?'
        r'(?:_(?P<limb>limb-[A-Za-z0-9]+))?'
        r'(?:_(?P<task>task-[A-Za-z0-9]+))?'
        r'(?:_(?P<run>run-[0-9]+))?'
        r'(?:_(?P<suffix>[^.]+))?'
        r'\.txt$',
        re.IGNORECASE,
    )

    def _audit_filename(self, basename: str) -> list[str]:
        """
        Return a list of human-readable issue strings for *basename*.
        Empty list = no issues found.
        """
        issues = []
        name, ext = os.path.splitext(basename)

        if ext.lower() != ".txt":
            issues.append(f"Extension '{ext}' — expected '.txt'")

        parts = name.split("_")

        # sub- entity
        sub_parts = [p for p in parts if p.startswith("sub-")]
        if not sub_parts:
            issues.append("Missing 'sub-<label>' entity  (e.g. sub-001)")
        elif len(sub_parts) > 1:
            issues.append(f"Duplicate 'sub-' entity: {sub_parts}")
        else:
            lbl = sub_parts[0][4:]
            if not lbl:
                issues.append("Empty sub- label")
            if not re.match(r'^[A-Za-z0-9]+$', lbl):
                issues.append(f"sub- label '{lbl}' contains non-alphanumeric characters")

        # ses- entity (optional but check if malformed)
        ses_parts = [p for p in parts if p.startswith("ses-")]
        if len(ses_parts) > 1:
            issues.append(f"Duplicate 'ses-' entity: {ses_parts}")
        elif ses_parts:
            lbl = ses_parts[0][4:]
            if not re.match(r'^[A-Za-z0-9]+$', lbl):
                issues.append(f"ses- label '{lbl}' contains non-alphanumeric characters")

        # limb- entity (optional)
        limb_parts = [p for p in parts if p.startswith("limb-")]
        if len(limb_parts) > 1:
            issues.append(f"Duplicate 'limb-' entity: {limb_parts}")

        # spaces / special characters
        if " " in name:
            issues.append("Filename contains spaces (use hyphens or underscores)")
        for ch in r'\/:*?"<>|':
            if ch in name:
                issues.append(f"Filename contains forbidden character '{ch}'")

        # Inconsistent capitalisation of known entities
        for entity in ("Sub-", "SES-", "Ses-", "LIMB-", "Limb-",
                       "TASK-", "Task-", "RUN-", "Run-"):
            if entity in basename:
                issues.append(
                    f"Entity '{entity}' should be lower-case  "
                    f"(e.g. '{entity.lower()}')")

        # Trailing / leading underscores
        if name.startswith("_") or name.endswith("_"):
            issues.append("Filename starts or ends with an underscore")

        # Double underscores
        if "__" in name:
            issues.append("Filename contains consecutive underscores '__'")

        return issues

    def _queue_rename_file(self):
        """
        Open the rename/audit dialog for the selected file.
        Checks BIDS naming conventions, shows issues, lets user type a new
        name, and if confirmed renames the file on disk + updates the queue.
        """
        sel = self._queue_tree.selection()
        if not sel:
            return
        ds = self._get_or_create_dataset()
        fe = ds.get_by_id(sel[0])
        if fe is None:
            return

        old_path = fe.path
        old_name = fe.basename
        issues   = self._audit_filename(old_name)

        # ── Build dialog ──────────────────────────────────────────────────────
        win = tk.Toplevel(self.root)
        win.title("Rename / audit filename")
        win.transient(self.root)
        win.grab_set()
        win.resizable(True, False)
        win.minsize(680, 10)

        # Current path
        tk.Label(win, text="Current path:", font=("TkDefaultFont", 9, "bold"),
                 anchor="w").grid(row=0, column=0, sticky="w", padx=10, pady=(12, 2))
        tk.Label(win, text=old_path, fg="#555", wraplength=640, justify="left",
                 anchor="w").grid(row=1, column=0, columnspan=2, sticky="w",
                                  padx=10, pady=(0, 8))

        ttk.Separator(win, orient="horizontal").grid(
            row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=4)

        # Audit results
        tk.Label(win, text="BIDS naming audit:",
                 font=("TkDefaultFont", 9, "bold"), anchor="w"
                 ).grid(row=3, column=0, sticky="w", padx=10, pady=(4, 2))

        audit_frm = tk.Frame(win, bd=1, relief="sunken", bg="#fffde7")
        audit_frm.grid(row=4, column=0, columnspan=2, sticky="ew",
                       padx=10, pady=(0, 8))
        if issues:
            for issue in issues:
                tk.Label(audit_frm, text=f"  ⚠  {issue}",
                         fg="#b26a00", bg="#fffde7",
                         font=("TkDefaultFont", 9), anchor="w"
                         ).pack(fill="x", padx=4, pady=1)
        else:
            tk.Label(audit_frm,
                     text="  ✅  No issues found — filename looks BIDS-compliant",
                     fg="#2e7d32", bg="#fffde7",
                     font=("TkDefaultFont", 9), anchor="w"
                     ).pack(fill="x", padx=4, pady=4)

        ttk.Separator(win, orient="horizontal").grid(
            row=5, column=0, columnspan=2, sticky="ew", padx=10, pady=4)

        # New name entry
        tk.Label(win, text="New filename:", font=("TkDefaultFont", 9, "bold"),
                 anchor="w").grid(row=6, column=0, sticky="w", padx=10, pady=(4, 2))

        name_var = tk.StringVar(value=old_name)
        entry = ttk.Entry(win, textvariable=name_var, width=60)
        entry.grid(row=7, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 4))
        entry.focus_set()
        entry.select_range(0, len(os.path.splitext(old_name)[0]))

        # Live preview of what the new path will be
        preview_var = tk.StringVar()
        def _update_preview(*_):
            nn = name_var.get().strip()
            new_path = os.path.join(os.path.dirname(old_path), nn)
            live_issues = self._audit_filename(nn)
            if live_issues:
                col  = "#b26a00"
                text = "⚠  " + "   |   ".join(live_issues[:3])
            else:
                col  = "#2e7d32"
                text = "✅  Looks good → " + new_path
            preview_var.set(text)
            preview_lbl.config(fg=col)
        name_var.trace_add("write", _update_preview)

        preview_lbl = tk.Label(win, textvariable=preview_var,
                               wraplength=640, justify="left",
                               font=("TkDefaultFont", 8), anchor="w")
        preview_lbl.grid(row=8, column=0, columnspan=2, sticky="w",
                         padx=10, pady=(0, 8))
        _update_preview()

        # BIDS template helper
        tk.Label(win,
                 text="Suggested pattern:  sub-<label>_ses-<label>_limb-<left|right>_<date>.txt",
                 fg="#888", font=("TkDefaultFont", 8)
                 ).grid(row=9, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 8))

        ttk.Separator(win, orient="horizontal").grid(
            row=10, column=0, columnspan=2, sticky="ew", padx=10, pady=4)

        warn_lbl = tk.Label(win, text="", fg="#d9534f",
                            font=("TkDefaultFont", 9))
        warn_lbl.grid(row=11, column=0, columnspan=2, sticky="w", padx=10)

        def _do_rename(_e=None):
            new_name = name_var.get().strip()
            if not new_name:
                warn_lbl.config(text="Name cannot be empty.")
                return
            if new_name == old_name:
                win.destroy()
                return
            new_path = os.path.join(os.path.dirname(old_path), new_name)
            if os.path.exists(new_path):
                warn_lbl.config(text=f"A file named '{new_name}' already exists in that folder.")
                return
            if not os.path.isfile(old_path):
                warn_lbl.config(text="Original file not found on disk — cannot rename.")
                return
            try:
                os.rename(old_path, new_path)
            except OSError as exc:
                warn_lbl.config(text=f"Rename failed: {exc}")
                return
            # Update FileEntry and dataset session
            fe.path  = new_path
            fe.label = new_name
            # Update derivatives_json path if it embeds the old basename stem
            if fe.derivatives_json:
                old_stem = os.path.splitext(old_name)[0]
                new_stem = os.path.splitext(new_name)[0]
                fe.derivatives_json = fe.derivatives_json.replace(
                    old_stem, new_stem)
            if self._dataset:
                # Update excluded_paths if somehow old path was there
                if old_path in self._dataset.excluded_paths:
                    self._dataset.excluded_paths.discard(old_path)
                    self._dataset.excluded_paths.add(new_path)
                self._dataset.save()
            # Update active file path if this is the currently loaded file
            if self.file_path.get() == old_path:
                self.file_path.set(new_path)
            self._queue_refresh()
            self._log(f"✏️  Renamed:  {old_name}  →  {new_name}")
            win.destroy()

        btn_bar = tk.Frame(win)
        btn_bar.grid(row=12, column=0, columnspan=2, pady=(4, 12))
        tk.Button(btn_bar, text="✏️  Rename file",
                  bg="#2196F3", fg="white", width=16,
                  command=_do_rename).pack(side="left", padx=8)
        tk.Button(btn_bar, text="Cancel", width=10,
                  command=win.destroy).pack(side="left", padx=4)
        entry.bind("<Return>", _do_rename)

        win.columnconfigure(0, weight=1)
        win.update_idletasks()
        # Centre over main window
        cx = self.root.winfo_rootx() + (self.root.winfo_width()  - win.winfo_width())  // 2
        cy = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_height()) // 2
        win.geometry(f"+{cx}+{cy}")

    def _queue_on_double_click(self, event):
        sel = self._queue_tree.selection()
        if not sel:
            return
        fe = self._get_or_create_dataset().get_by_id(sel[0])
        if fe is None:
            return
        self._current_file_entry = fe
        self.file_path.set(fe.path)
        self._file_ready = False

        # Switch to File Processing tab
        self.notebook.select(1)

        # Restore saved session if available
        session_data = None
        if fe.derivatives_json and os.path.isfile(fe.derivatives_json):
            try:
                from .dataset_session import _to_abs  # relative-path resolver
                with open(fe.derivatives_json, encoding="utf-8") as fh:
                    saved = json.load(fh)
                # Resolve source_file from relative → absolute using the session
                # JSON's own directory as the anchor.  This makes sessions
                # portable across cloud mount-points / different drive letters.
                json_dir = os.path.dirname(os.path.abspath(fe.derivatives_json))
                raw_src  = saved.get("source_file", "")
                if raw_src:
                    abs_src = _to_abs(raw_src, json_dir)
                    if os.path.isfile(abs_src) and abs_src != fe.path:
                        self._log(f"ℹ️  Source file re-resolved for this machine: {abs_src}")
                        fe.path = abs_src
                        self.file_path.set(abs_src)
                session_data = saved.get("inspector_session")
                # Restore the stim_codes list from the full payload so the
                # checkbox restore in _load_file sees the correct set.
                saved_codes = saved.get("stim_codes", [])
                if saved_codes:
                    fe.stim_codes = saved_codes
                # Restore torque channel choice
                saved_ch = saved.get("torque_channel", "")
                if saved_ch:
                    fe.torque_channel = saved_ch
                    self._channel_var.set(saved_ch)
                # Restore filter settings so the label updates correctly
                saved_filt = saved.get("filter_settings", {})
                if saved_filt:
                    self._last_filter_settings = saved_filt
                    self._filter_lbl.config(text=filter_describe(saved_filt),
                                            fg='#2196F3')
                if fe.stim_codes:
                    self._log(f"💾 Restored session — {len(fe.stim_codes)} stim code(s): "
                              f"{', '.join(fe.stim_codes)}")
            except Exception as e:
                self._log(f"⚠️  Could not restore session: {e}")

        self._log(f"📄 Loading: {fe.basename}")
        fe.mark_in_progress()
        if self._dataset:
            self._dataset.save()
        self._queue_refresh()

        # Auto-load the file, carrying saved session
        self._load_file(session_data=session_data)

    # ═════════════════════════════════════════════════════════════════════════
    # File loading
    # ═════════════════════════════════════════════════════════════════════════

    def _bids_sub_label_for_file(self, filepath: str) -> str:
        """
        Derive the BIDS-compliant derivatives sub-folder from a filename.

        Parsing priority:
          1. Manual override field (if non-empty)
          2. sub-XXX/ses-XXX parsed from filename
          3. sub-XXX alone (no session found)
          4. Empty string → save directly in derivatives/

        Examples
        --------
        sub-002_ses-1_limb-right_250411.txt  →  sub-002/ses-1
        sub-003_250501.txt                   →  sub-003
        random_export.txt                    →  ""
        """
        override = self._sub_label_override.get().strip()
        if override:
            return override

        bn    = os.path.basename(filepath)
        parts = bn.split('_')
        sub   = next((p for p in parts if p.startswith('sub-')), '')
        ses   = next((p for p in parts if p.startswith('ses-')), '')

        if sub and ses:
            return os.path.join(sub, ses)
        elif sub:
            return sub
        return ''

    def _set_inspector_state(self, state: str, msg: str):
        """
        Central helper to update both the Open Inspector button and status label.

        state : 'loading'  — button disabled, shows spinner text
                'ready'    — button enabled, green
                'open'     — button disabled (inspector already open)
                'disabled' — button disabled, neutral message
        """
        self._inspect_btn_state.config(text=msg)
        if state == 'ready':
            self._open_inspector_btn.config(
                state="normal", bg="#4caf50", fg="white")
        elif state == 'open':
            self._open_inspector_btn.config(
                state="disabled", bg="#888888", fg="white")
        else:   # 'loading' or 'disabled'
            self._open_inspector_btn.config(
                state="disabled", bg="#cccccc", fg="#666666")

    def _load_file(self, session_data=None):
        path = self.file_path.get()
        if not path:
            messagebox.showwarning("No file", "Please select a file first.")
            return

        # File size for the progress label
        try:
            file_bytes = os.path.getsize(path)
            if file_bytes >= 1_048_576:
                size_str = f"{file_bytes / 1_048_576:.1f} MB"
            else:
                size_str = f"{file_bytes / 1024:.0f} KB"
        except OSError:
            file_bytes = 0
            size_str = "unknown size"

        self._log(f"Reading: {os.path.basename(path)}  ({size_str})")
        self._set_inspector_state("loading", "⏳ Loading…")

        # Show progress bar
        self._load_progress['value'] = 0
        self._load_progress_label.config(text=f"Reading  {size_str}…")
        self._load_progress_frame.pack(fill='x', padx=10, pady=(0, 4),
                                       before=self._log_text.master)
        self.root.update_idletasks()

        # ── Parse on a background thread so the UI stays responsive ──────────
        result_holder:   list = []
        progress_holder: list = [0, ""]   # [pct 0-100, stage_label]

        def _do_parse():
            try:
                progress_holder[:] = [5, "Reading & parsing…"]
                channel_data, srcs, fs, stim_data = parse_file(path)
                progress_holder[:] = [100, "Done"]
                result_holder.append(('ok', channel_data, srcs, fs, stim_data))
            except Exception as exc:
                result_holder.append(('err', exc))
                progress_holder[:] = [0, "Error"]

        def _on_parse_done():
            pct, stage = progress_holder
            self._load_progress['value'] = pct
            self._load_progress_label.config(
                text=f"{stage}  ({size_str})" if pct < 100 else f"✅ Loaded  ({size_str})")

            if not result_holder:
                self.root.after(100, _on_parse_done)
                return

            item = result_holder[0]
            if item[0] == 'err':
                self._load_progress_frame.pack_forget()
                self._set_inspector_state("disabled",
                    "Select a file in Dataset Setup to begin")
                messagebox.showerror("Parse error", str(item[1]))
                return

            _, channel_data, srcs, fs, stim_data = item
            try:
                self._finish_load(path, stim_data, channel_data, srcs, fs, session_data)
            except Exception as _e:
                import traceback
                self._load_progress_frame.pack_forget()
                self._set_inspector_state("disabled", "Select a file in Dataset Setup to begin")
                self._log(f"❌ Load error: {_e}\n{traceback.format_exc()}")

        t = threading.Thread(target=_do_parse, daemon=True)
        t.start()
        self.root.after(100, _on_parse_done)

    def _finish_load(self, path, stim_data, channel_data, srcs, fs, session_data):
        """Called on the main thread once background parsing is complete."""

        # If parse_file couldn't detect fs, ask the user
        if not fs:
            fs = simpledialog.askinteger(
                "Sampling rate", "Enter sampling rate (Hz):", initialvalue=5000)
            if not fs:
                self._set_inspector_state("disabled", "Select a file in Dataset Setup to begin")
                return

        names = list(channel_data.keys())
        self._log(f"  Channels found: {', '.join(names)}")
        self._log(f"  Sampling rate: {fs} Hz")

        # Populate channel dropdown.
        # The preferred channel is chosen automatically, and its ABSENCE is
        # logged loudly: falling back to the first channel analyses cleanly
        # and produces plausible numbers from the wrong signal.
        self._channel_dd.config(state='readonly', values=names)
        saved_ch = self._channel_var.get()
        if saved_ch not in names:
            chosen, ok = batch_defaults.choose_channel(names)
            self._channel_var.set(chosen)
            if ok:
                self._log(f"  Torque channel: {chosen}")
            else:
                self._log(f"  ⚠️  No "
                          f"'{batch_defaults.PREFERRED_TORQUE_CHANNEL}' "
                          f"channel — using '{chosen}'. Check this is the "
                          f"torque signal.")

        # Marker sources
        if not srcs:
            messagebox.showerror("No markers",
                "No Marker/Event channels found in this file.")
            self._set_inspector_state("disabled", "Select a file in Dataset Setup to begin")
            return
        self._source_dd.config(state='readonly', values=srcs)
        if self._source_var.get() not in srcs:
            self._source_var.set(srcs[0])
        self._log(f"  Marker sources: {', '.join(srcs)}")

        # ── Stim times — use pre-parsed stim_data from parse_file ─────────────
        source = self._source_var.get()
        stim   = stim_data.get(source, {})
        if not stim:
            messagebox.showerror("No stim events",
                f'No events found under "{source}"')
            self._set_inspector_state("disabled", "Select a file in Dataset Setup to begin")
            return

        self._log(f"  Stim codes: {list(stim.keys())}")

        # ── Stim code checkboxes ─────────────────────────────────────────────
        # A saved per-file selection always wins, so re-opening a file cannot
        # quietly change which events were analysed. Otherwise the defaults
        # apply, and a default that is missing from this file is flagged.
        fe_codes = list(getattr(self._current_file_entry, 'stim_codes', []) or [])
        available = sorted(stim.keys())
        ticked, missing = batch_defaults.choose_codes(available, fe_codes)

        for w in self._stim_codes_frame.winfo_children():
            w.destroy()
        self._stim_code_vars = {}
        for code in available:
            v = tk.BooleanVar(value=(code in ticked))
            tk.Checkbutton(self._stim_codes_frame, text=code,
                           variable=v).pack(side='left', padx=4)
            self._stim_code_vars[code] = v

        if ticked:
            self._log(f"  Stim codes selected: {', '.join(ticked)}"
                      + ("  (from saved session)" if fe_codes else "  (default)"))
        if missing:
            self._log(f"  ⚠️  Expected stim code(s) not in this file: "
                      f"{', '.join(missing)}")
        if not ticked:
            self._log("  ⚠️  No stim codes selected — nothing will be "
                      "analysed until you tick one.")

        # Store state for inspector launch
        self._loaded_channel_data  = channel_data
        self._loaded_fs            = fs
        self._loaded_stim_dict     = stim          # current source's codes
        self._pending_session_data = session_data
        self._file_ready           = True

        # Update auto BIDS path display
        auto_path = self._bids_sub_label_for_file(path)
        if auto_path:
            self._bids_path_var.set(f"derivatives/{auto_path.replace(chr(92), '/')}/")
        else:
            self._bids_path_var.set("derivatives/  (no sub-/ses- in filename)")

        self._set_inspector_state("ready", "✅ Ready")

        # Log a useful summary line including signal duration
        total_samples = max((len(arr) for arr in channel_data.values()), default=0)
        duration_s    = total_samples / fs if fs else 0
        n_trials      = sum(len(v) for v in stim.values())
        self._log(f"✅ Loaded — {duration_s:.0f} s signal, "
                  f"{n_trials} stim events across {len(stim)} code(s)")

        # Hide progress bar now that loading is done
        self._load_progress_frame.pack_forget()

        # If a previous session exists, note it in the status label so the
        # user knows marks will be restored when they open the inspector.
        if session_data is not None:
            self._set_inspector_state(
                "ready",
                "✅ Ready  (previous session will be restored — review settings then open inspector)")
        # No auto-open: let the user review/adjust stim codes, marker source,
        # filter, etc. before committing to an inspector window.

    # ═════════════════════════════════════════════════════════════════════════
    # Filter configuration
    # ═════════════════════════════════════════════════════════════════════════

    def _configure_filter(self):
        if not self._file_ready:
            messagebox.showinfo("Load file first",
                "Please load a file before configuring the filter.")
            return
        torque_ch   = self._channel_var.get()
        sig_raw     = self._loaded_channel_data.get(torque_ch)
        if sig_raw is None:
            return

        # Collect stim times for representative preview snippet
        stim_times_all = []
        for code, v in self._stim_code_vars.items():
            if v.get():
                stim_times_all.extend(self._loaded_stim_dict.get(code, []))
        stim_times_all = sorted(stim_times_all)

        from .filter_preview import preview_and_choose_filter
        fn, settings = preview_and_choose_filter(
            self.root, sig_raw, self._loaded_channel_data.rate(torque_ch, self._loaded_fs),
            stim_times=np.array(stim_times_all) if stim_times_all else None,
            initial=self._last_filter_settings)

        if fn is not None:
            self._last_filter_settings = settings or {}
            desc = filter_describe(self._last_filter_settings)
            self._filter_lbl.config(text=desc, fg="#333")
            self._log(f"🔧 Filter configured: {desc}")
        else:
            # Turning the filter off clears the settings: the filter is built
            # from them, so leaving them would quietly re-apply it.
            self._last_filter_settings = {}
            self._filter_lbl.config(text="No filter (pass-through)", fg="#888")
            self._log("🔧 Filter off (pass-through)")

    # ═════════════════════════════════════════════════════════════════════════
    # Inspector launch
    # ═════════════════════════════════════════════════════════════════════════

    def _open_inspector(self):
        if not self._file_ready:
            messagebox.showinfo("Load file first", "Please load a file first.")
            return
        if self._inspector_open:
            # If the window still exists, bring it to the front rather than
            # showing an error — covers the case where it is hidden behind
            # the main window.
            if hasattr(self, '_inspector_window_ref') and self._inspector_window_ref:
                try:
                    self._inspector_window_ref.window.lift()
                    self._inspector_window_ref.window.focus_force()
                    return
                except Exception:
                    pass
            # Flag is stale — reset it and allow re-open
            self._inspector_open = False

        torque_ch = self._channel_var.get()
        if torque_ch not in self._loaded_channel_data:
            messagebox.showerror("Channel error",
                f"Channel '{torque_ch}' not found.")
            return

        sig_raw = self._loaded_channel_data[torque_ch].copy()
        # The torque channel's own rate and start: a .smr can hold channels
        # at different rates, and the first channel's rate is not this one's.
        fs_t = self._loaded_channel_data.rate(torque_ch, self._loaded_fs)

        # Apply signal flip check
        from .flip_polarity_v2 import auto_flip_if_needed
        sig_raw, flipped = auto_flip_if_needed(sig_raw, fs_t,
                                                 parent=self.root)
        # Recorded, not just logged. On a Biodex the sign of the torque
        # depends on which leg is in the chair, so the flip is a property of
        # the recording, and a re-run that did not re-apply it would analyse
        # an upside-down trace and report plausible-looking nonsense. It is
        # handed to the inspector, which saves it with the session.
        # Logged either way. With the dialog auto-applied on decisive calls,
        # a silent non-flip would leave no record that polarity was even
        # considered, and a batch of 97 files needs the decision visible.
        self._log("⚠️  Signal inverted (×–1)" if flipped
                  else "↔  Polarity kept as recorded")

        # Keep a copy of the raw signal before filtering so the inspector
        # can re-filter live if the user changes filter settings mid-session
        sig_raw_unfiltered = sig_raw.copy()

        # Apply the filter, built now at this channel's rate. If it cannot be
        # built or applied, stop: opening unfiltered, or with a different
        # filter, would give results that do not match the recorded settings.
        try:
            filt = build_filter_fn(self._last_filter_settings, fs_t)
            if filt is not None:
                sig_raw = filt(sig_raw)
                self._log(f"🔧 Filter applied "
                          f"({filter_describe(self._last_filter_settings)})")
        except Exception as exc:
            messagebox.showerror(
                "Filter cannot be applied",
                f"The filter settings ({filter_describe(self._last_filter_settings)}) "
                f"cannot be used on '{torque_ch}' at {fs_t:g} Hz: {exc}\n\n"
                "Change them in Configure filter, then open the inspector.")
            return

        # Build stim arrays from checked codes
        chosen = [c for c, v in self._stim_code_vars.items() if v.get()]
        if not chosen:
            messagebox.showwarning("No stim codes",
                "Please select at least one stim code.")
            return

        et, ec = [], []
        for c in chosen:
            times = self._loaded_stim_dict.get(c, [])
            et.extend(times)
            ec.extend([c] * len(times))
        order = np.argsort(et)
        et = np.array(et)[order]
        ec = np.array(ec)[order]

        # Drop events past end of signal
        dur  = self._loaded_channel_data.start(torque_ch) + len(sig_raw) / fs_t
        mask = et < dur
        if not mask.any():
            messagebox.showerror("No valid events",
                "All stim times are past the end of the signal.")
            return
        et, ec = et[mask], ec[mask]

        # Update FileEntry stim codes
        if self._current_file_entry is not None:
            self._current_file_entry.stim_codes      = sorted(chosen)
            self._current_file_entry.torque_channel  = torque_ch

        self._log(f"🔍 Opening inspector  ({len(et)} trials, "
                  f"{len(chosen)} code(s))")

        session_data = getattr(self, '_pending_session_data', None)
        self._pending_session_data = None

        # ── Create the inspector window ───────────────────────────────────────
        # Set flag *inside* try so a construction failure resets it cleanly.
        TwitchInspectorWindow = _get_inspector()
        try:
            self._inspector_open = True
            self._set_inspector_state("open", "🔍 Inspector is open")

            insp = TwitchInspectorWindow(
                parent          = self.root,
                sig             = sig_raw,
                fs              = fs_t,
                times           = et,
                codes           = ec,
                input_file      = self.file_path.get(),
                channel_data    = self._loaded_channel_data,
                torque_channel  = torque_ch,
                on_finish       = self._on_inspector_finish,
                session_data    = session_data,
                sig_raw         = sig_raw_unfiltered,
                filter_settings = self._last_filter_settings,
            )
            insp.flipped = bool(flipped)
            # Keep a weak reference so we can lift the window if needed
            self._inspector_window_ref = insp

            # Ensure the Toplevel is actually visible and on top
            insp.window.update_idletasks()
            insp.window.lift()
            insp.window.focus_force()

        except Exception as e:
            self._inspector_open = False
            self._inspector_window_ref = None
            self._set_inspector_state("disabled", "Select a file in Dataset Setup to begin")
            self._log(f"❌ Inspector failed to open: {e}")
            import traceback
            self._log(traceback.format_exc())
            messagebox.showerror("Inspector error",
                f"Failed to open the inspector:\n\n{e}")

    def _on_inspector_finish(self, inspector):
        """Called by the inspector's Save & Finish or window-close."""
        self._inspector_open = False
        self._inspector_window_ref = None
        self._set_inspector_state("ready", "✅ Ready")

        # ── Auto-save inspector session ───────────────────────────────────────
        self._autosave_inspector_session(inspector)

        # ── Ask whether to write full outputs ────────────────────────────────
        deriv = self.derivatives_path.get()
        if not deriv:
            deriv = filedialog.askdirectory(
                title="Choose derivatives folder to save outputs")
            if deriv:
                self.derivatives_path.set(deriv)
                self._update_deriv_status_bar()

        if not deriv:
            self._log("⚠️  No derivatives folder — outputs not saved.")
            inspector.window.destroy()
            return

        save_pngs = messagebox.askyesno(
            "Save figures?",
            "Save MVC and twitch PNG figures for each trial?")

        sub_label = self._bids_sub_label_for_file(
            inspector.input_file or self.file_path.get())
        self._log(f"📁 Save path: derivatives/{sub_label.replace(chr(92), '/')}/" if sub_label else "📁 Save path: derivatives/")
        try:
            write_outputs = _get_write_outputs()
            fe = self._current_file_entry
            result = write_outputs(
                inspector        = inspector,
                derivatives_root = deriv,
                sub_label        = sub_label,
                save_pngs        = save_pngs,
                context          = {
                    "mode": "interactive",
                    "flipped": bool(getattr(inspector, "flipped", False)),
                    "marker_source": self._source_var.get(),
                    "stim_codes": [c for c, v in self._stim_code_vars.items() if v.get()],
                    "angle_channel": getattr(inspector, "angle_channel", None) or "",
                    "session": {"file": os.path.basename(getattr(fe, "derivatives_json", "") or "")},
                },
            )
            self._log(f"✅ CSV saved: {result['csv_file']}")
            for p in result.get('summary_files', []):
                self._log(f"   Summary: {p}")
            self._log(f"   Provenance: {result['provenance_file']}")
            self._log(f"   Definitions: {result['defs_file']}")
            if result['figures_dir']:
                self._log(f"   Figures: {result['figures_dir']}")
            for w in result.get('warnings', []):
                self._log(f"⚠️  {w}")
            unc = result['record']['marks'].get('marks_auto_unconfirmed')
            if isinstance(unc, int) and unc:
                self._log(f"⚠️  {unc} auto-placed mark(s) were exported without being "
                          f"confirmed (Marks_Unconfirmed column).")

            # Mark complete in dataset
            if fe is not None:
                fe.mark_complete()
                # The inspector's channel: the analyst may have switched it.
                fe.torque_channel = inspector.torque_channel
                if self._dataset:
                    self._dataset.save()
                self._queue_refresh()

            messagebox.showinfo(
                "Outputs saved",
                f"CSV:  {result['csv_file']}\n"
                f"Defs: {result['defs_file']}"
                + (f"\nFigs: {result['figures_dir']}" if result['figures_dir'] else "")
                + "".join(f"\n\n⚠ {w}" for w in result.get('warnings', [])))

        except Exception as e:
            self._log(f"❌ Save error: {e}")
            messagebox.showerror("Save error", str(e))

        inspector.window.destroy()

    def _autosave_inspector_session(self, inspector):
        """
        Silently persist all inspector decisions to a JSON sidecar.

        Cloud-storage portability: ``source_file`` is stored as a path
        **relative to the session JSON file's own directory**.  On any
        other machine the absolute path is reconstructed from that relative
        path + the JSON's actual on-disk location, so differing cloud
        mount-points are handled transparently.
        """
        from .dataset_session import _to_rel  # relative-path helper

        deriv = self.derivatives_path.get()
        fe    = self._current_file_entry
        if not deriv or not fe:
            return
        try:
            # Same 'beh' folder and same naming as the exported results, so
            # a recording's session and its outputs sit together.
            sub_label = self._bids_sub_label_for_file(fe.path)
            save_dir = naming.output_dir(deriv, sub_label)
            savepath = os.path.join(save_dir, naming.session_json(fe.path))

            # Store source_file relative to the session JSON directory so
            # the path resolves correctly on any machine / cloud mount-point.
            rel_source = _to_rel(fe.path, save_dir)

            from . import provenance as P
            previous = {}
            if os.path.isfile(savepath):
                try:
                    with open(savepath, encoding="utf-8") as fh:
                        previous = json.load(fh)
                except (OSError, ValueError):
                    previous = {}
            insp_session = inspector.to_session_dict()

            payload = {
                "saved_at":          datetime.datetime.now().isoformat(),
                "tool_version":      TOOL_VERSION,
                "analyst":           P.analyst_name(),
                # Relative path — resolved on load using the JSON's own location
                "source_file":       rel_source,
                # Absolute path kept as a human-readable hint only; not used
                # programmatically on load (avoids machine-specific breakage).
                "source_file_abs_hint": fe.path,
                "torque_channel":    inspector.torque_channel,
                # Needed to reproduce the analysis without a person present.
                # "flipped" is leg-dependent on a Biodex; "marker_source"
                # stops a re-run guessing the event channel and silently
                # picking Keyboard instead of DigMark.
                "flipped":           bool(getattr(inspector, "flipped", False)),
                "marker_source":     self._source_var.get(),
                "fs":                inspector.fs,   # the torque channel's rate
                "stim_codes":        [c for c, v in self._stim_code_vars.items()
                                      if v.get()],
                "filter_settings":   getattr(inspector, 'filter_settings',
                                               self._last_filter_settings),
                "sub_label":         self._bids_sub_label_for_file(fe.path),
                # Per-file copy of the analysis settings. The shared
                # definitions file shows only the current state, so this is
                # what ties a particular result to the thresholds it used.
                "settings":          app_settings.as_dict(),
                "inspector_session": insp_session,
            }
            # Keys this version does not write (a study's own scripts add
            # some) are carried over, and the history is appended to.
            for k, v in previous.items():
                payload.setdefault(k, v)
            payload["history"] = list(previous.get("history") or []) + [
                P.history_entry("saved", previous or None, insp_session,
                                previous_version=(P.session_version(previous)
                                                  if previous else ""))]
            P.save_json_atomic(savepath, payload)

            fe.derivatives_json = savepath
            if self._dataset:
                self._dataset.save()
            self._log(f"💾 Session auto-saved → {os.path.basename(savepath)}")
        except Exception as e:
            self._log(f"⚠️  Auto-save failed: {e}")

    # ═════════════════════════════════════════════════════════════════════════
    # About dialog
    # ═════════════════════════════════════════════════════════════════════════

    def _show_about(self):
        win = tk.Toplevel(self.root)
        win.title("About Twitch Torque Analyser")
        win.resizable(False, False)
        win.transient(self.root)
        tk.Label(win, text="Twitch Torque Analyser",
                 font=("TkDefaultFont", 13, "bold")).pack(pady=(16, 2))
        tk.Label(win, text=f"Version {TOOL_VERSION}").pack()
        tk.Label(win,
                 text="Spike2 twitch torque inspection and metric extraction.\n"
                      "Saves to BIDS-style derivatives with 'twitch_torque_'\n"
                      "prefixed outputs, compatible with MEP-CMAP derivatives.",
                 justify="center").pack(padx=20, pady=(8, 12))
        tk.Button(win, text="Close", width=10,
                  command=win.destroy).pack(pady=(0, 14))
        win.update_idletasks()
        cx = self.root.winfo_rootx() + (self.root.winfo_width()  - win.winfo_width())  // 2
        cy = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_height()) // 2
        win.geometry(f"+{cx}+{cy}")
        win.grab_set()


# ═════════════════════════════════════════════════════════════════════════════
# Helpers
# ═════════════════════════════════════════════════════════════════════════════
