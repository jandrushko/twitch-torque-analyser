"""
twitch_torque.stage2
~~~~~~~~~~~~~~~~~~~~
Stage 2 — Group Analysis mixin.

Provides:
  • Scan derivatives folder for all twitch_torque_*_trials.csv files
  • Per-session summary statistics (mean ± SD per StimCode × JointAngle)
  • Study design table — add between/within-subjects group columns,
    assign values per participant/session
  • Build group-level trial CSV (LME-ready, one row per trial)
  • Build group-level summary CSV (one row per participant/session/condition)

Mixed into TwitchTorqueApp via Stage2Mixin.
"""

from __future__ import annotations
import os
import json
import pathlib
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

import numpy as np
import pandas as pd

from . import naming as _naming


# Columns that are NEVER summarised (identifiers, flags, timestamps, text)
_NON_METRIC_COLS = {
    'Index', 'StimCode', 'StimTime', 'StimTime (s)',
    'JointAngle', 'Trial_Invalid', 'Overall_Quality',
    'Plateau_Warning', 'MVC_Submaximal_Flag',
    'Participant', 'Session', 'Limb',
    # time-stamp columns — meaningful but not averaged
    'MVC_Onset', 'MVC_Onset (s)', 'MVC_Offset', 'MVC_Offset (s)',
    'Onset', 'Onset (s)', 'Offset', 'Offset (s)',
    'PeakTime', 'PeakTime (s)',
    'FWHM_start', 'FWHM_start (s)', 'FWHM_end', 'FWHM_end (s)',
    # VA audit columns: which trial was the control, and how far away it
    # was. Diagnostics, not results, so never averaged.
    'VA_Control_Index', 'VA_Control_Gap', 'VA_Control_Gap (s)',
    'TrialType',
    # Where the joint was (position channel units): sorts trials, not a result.
    'JointPosition', 'JointPosition (position channel units)',
}


def trial_type(df: 'pd.DataFrame') -> 'pd.Series':
    """'superimposed' for trials with an MVC onset marked, else 'resting'.

    The same stimulus code is often used for both (in the development dataset code F
    covers 145 resting and 101 superimposed twitches), so summarising by
    code alone would average SIT with resting twitches.
    """
    import pandas as _pd
    col = next((c for c in ('MVC_Onset (s)', 'MVC_Onset') if c in df.columns),
               None)
    if col is None:
        return _pd.Series('resting', index=df.index)
    has_mvc = _pd.to_numeric(df[col], errors='coerce').notna()
    return has_mvc.map({True: 'superimposed', False: 'resting'})


def _metric_cols_from_df(df: 'pd.DataFrame') -> list:
    """
    Return all numeric columns in *df* that are not identifiers/flags.
    Works regardless of whether column names have unit suffixes or not.
    """
    numeric = df.select_dtypes(include='number').columns.tolist()
    return [c for c in numeric if c not in _NON_METRIC_COLS]



class Stage2Mixin:
    """
    Mixin providing the Stage 2 (Group Analysis) tab.
    All methods intended to be used as part of TwitchTorqueApp.
    """

    # ─────────────────────────────────────────────────────────────────────────
    # Tab construction (lazy — built on first visit)
    # ─────────────────────────────────────────────────────────────────────────

    def _build_stage2_tab(self, parent):
        """Construct the full Stage 2 panel inside *parent*."""

        # ── Toolbar ───────────────────────────────────────────────────────────
        toolbar = tk.Frame(parent)
        toolbar.pack(fill="x", padx=10, pady=(10, 4))

        tk.Label(toolbar, text="Derivatives folder:").pack(side="left")
        self._s2_deriv_var = tk.StringVar(
            value=self.derivatives_path.get() if hasattr(self, "derivatives_path") else "")
        tk.Entry(toolbar, textvariable=self._s2_deriv_var, width=50,
                 state="readonly", fg="#555").pack(side="left", padx=(4, 2))
        tk.Button(toolbar, text="Browse…",
                  command=self._s2_browse_deriv).pack(side="left")
        tk.Button(toolbar, text="🔍 Scan",
                  command=self._s2_scan).pack(side="left", padx=(10, 0))
        tk.Button(toolbar, text="💾 Save design",
                  command=self._s2_save_design).pack(side="left", padx=(6, 0))
        tk.Button(toolbar, text="📂 Load design",
                  command=self._s2_load_design).pack(side="left", padx=(2, 0))

        tk.Button(toolbar,
                  text="▶  Build group files",
                  bg="#4caf50", fg="white",
                  font=("TkDefaultFont", 9, "bold"),
                  command=self._s2_run).pack(side="right", padx=(0, 4))

        # ── Group column manager ──────────────────────────────────────────────
        col_bar = tk.Frame(parent)
        col_bar.pack(fill="x", padx=10, pady=(0, 4))
        tk.Label(col_bar, text="Group columns:  ").pack(side="left")
        tk.Button(col_bar, text="+ Add column",
                  command=self._s2_add_column).pack(side="left", padx=(0, 8))
        self._s2_col_buttons_frame = tk.Frame(col_bar)
        self._s2_col_buttons_frame.pack(side="left")

        # ── Help text ─────────────────────────────────────────────────────────
        tk.Label(parent,
                 text="Double-click Include to toggle.  "
                      "Double-click a group column cell to assign a value.  "
                      "Right-click a column header to rename/delete.",
                 fg="grey", font=("TkDefaultFont", 8)).pack(anchor="w", padx=10)

        # ── Assignment table ──────────────────────────────────────────────────
        tbl = tk.Frame(parent)
        tbl.pack(fill="both", expand=True, padx=10, pady=(2, 4))

        hs = ttk.Scrollbar(tbl, orient="horizontal")
        hs.pack(side="bottom", fill="x")
        vs = ttk.Scrollbar(tbl, orient="vertical")
        vs.pack(side="right", fill="y")

        self._s2_tree = ttk.Treeview(
            tbl, show="headings", selectmode="browse",
            yscrollcommand=vs.set, xscrollcommand=hs.set)
        self._s2_tree.pack(fill="both", expand=True)
        vs.config(command=self._s2_tree.yview)
        hs.config(command=self._s2_tree.xview)

        self._s2_tree.bind("<Double-1>", self._s2_on_double_click)
        self._s2_tree.bind("<Button-3>", self._s2_on_right_click)

        # ── Bottom bar ────────────────────────────────────────────────────────
        bot = tk.Frame(parent)
        bot.pack(fill="x", padx=10, pady=(0, 6))
        tk.Button(bot, text="Select all",
                  command=lambda: self._s2_set_all_include(True)).pack(
            side="left", padx=(0, 4))
        tk.Button(bot, text="Deselect all",
                  command=lambda: self._s2_set_all_include(False)).pack(side="left")
        self._s2_status = tk.Label(bot, text="", anchor="e", fg="grey")
        self._s2_status.pack(side="right")

        # ── Internal state ────────────────────────────────────────────────────
        self._s2_group_cols: list[dict] = []   # [{"name": str, "type": "between"|"within"}]
        self._s2_group_vals: dict       = {}   # {col_name: [allowed values]}
        self._s2_rows:       list[dict] = []   # one dict per scanned session

        self._s2_rebuild_tree_columns()
        self._s2_update_status()

        # Auto-populate if derivatives already set
        if self._s2_deriv_var.get():
            parent.after(150, self._s2_scan)

    # ─────────────────────────────────────────────────────────────────────────
    # Browse / scan
    # ─────────────────────────────────────────────────────────────────────────

    def _s2_browse_deriv(self):
        folder = filedialog.askdirectory(
            title="Select derivatives folder", mustexist=True)
        if folder:
            self._s2_deriv_var.set(folder)
            if hasattr(self, "derivatives_path"):
                self.derivatives_path.set(folder)
            self._s2_scan()

    def _s2_scan(self):
        """Walk derivatives folder for twitch_torque_*_trials.csv files."""
        root_dir = self._s2_deriv_var.get().strip()
        if not root_dir:
            if hasattr(self, "derivatives_path"):
                root_dir = self.derivatives_path.get().strip()
        if not root_dir or not os.path.isdir(root_dir):
            messagebox.showerror("No folder",
                "Please set or browse to the derivatives folder first.",
                parent=self.root)
            return

        # Resolve to the actual derivatives/ subfolder if needed
        deriv_dir = root_dir
        candidate = os.path.join(root_dir, "derivatives")
        if os.path.isdir(candidate):
            deriv_dir = candidate

        found = []
        for dirpath, _, filenames in os.walk(deriv_dir):
            for fn in sorted(filenames):
                # naming.is_trials_csv, not a literal prefix. Outputs now
                # lead with the recording name and sit in a 'beh' folder,
                # so a startswith("twitch_torque_") test would have found
                # nothing and reported an empty study.
                if _naming.is_trials_csv(fn):
                    csv_path = os.path.join(dirpath, fn)
                    # Parse BIDS fields from folder path
                    parts = pathlib.Path(dirpath).parts
                    _sub  = next((p for p in parts if p.startswith("sub-")), "")
                    _ses  = next((p for p in parts if p.startswith("ses-")), "")
                    # Also try parsing from filename itself as fallback
                    fn_parts = fn.split("_")
                    if not _sub:
                        _sub = next((p for p in fn_parts if p.startswith("sub-")), "")
                    if not _ses:
                        _ses = next((p for p in fn_parts if p.startswith("ses-")), "")

                    # Parse limb from folder or filename
                    _limb = next((p.split("-", 1)[1] for p in fn_parts
                                  if p.startswith("limb-")), "")

                    # Read stim codes and joint angles from the CSV header
                    stim_codes   = []
                    joint_angles = []
                    n_trials     = 0
                    try:
                        df_peek = pd.read_csv(csv_path, nrows=500)
                        if "StimCode" in df_peek.columns:
                            stim_codes = sorted(df_peek["StimCode"].dropna().unique().tolist())
                        if "JointAngle" in df_peek.columns:
                            joint_angles = sorted(df_peek["JointAngle"].dropna().unique().tolist())
                        n_trials = len(df_peek)
                    except Exception:
                        pass

                    found.append({
                        "include":      True,
                        "participant":  _sub,
                        "session":      _ses,
                        "limb":         _limb,
                        "stim_codes":   ", ".join(str(s) for s in stim_codes),
                        "joint_angles": ", ".join(str(a) for a in joint_angles),
                        "n_trials":     n_trials,
                        "_csv_path":    csv_path,
                        "_filename":    fn,
                    })

        if not found:
            messagebox.showinfo("Nothing found",
                "No twitch_torque_*_trials.csv files found.\n"
                "Process files in Stage 1 first.",
                parent=self.root)
            return

        # Merge: preserve existing group assignments for known sessions
        existing = {(r["participant"], r["session"], r.get("limb", "")): r
                    for r in self._s2_rows}
        merged = []
        for row in found:
            key = (row["participant"], row["session"], row.get("limb", ""))
            if key in existing:
                old = existing[key].copy()
                old.update({k: v for k, v in row.items()
                            if not k.startswith("_")
                            and k not in self._s2_group_cols})
                old["_csv_path"] = row["_csv_path"]
                old["_filename"] = row["_filename"]
                merged.append(old)
            else:
                for gc in self._s2_group_cols:
                    row[gc["name"]] = ""
                merged.append(row)

        merged.sort(key=lambda r: (r["participant"], r["session"], r.get("limb", "")))
        self._s2_rows = merged
        self._s2_refresh_tree()
        self._s2_update_status()

    # ─────────────────────────────────────────────────────────────────────────
    # Tree column management
    # ─────────────────────────────────────────────────────────────────────────

    def _s2_rebuild_tree_columns(self):
        fixed = ["include", "participant", "session", "limb",
                 "stim_codes", "joint_angles", "n_trials"]
        group_names = [gc["name"] for gc in self._s2_group_cols]
        all_cols = fixed + group_names

        self._s2_tree["columns"] = all_cols
        col_widths = {
            "include":      55, "participant": 90, "session": 70,
            "limb":         70, "stim_codes": 100, "joint_angles": 100,
            "n_trials":     65,
        }
        col_labels = {
            "include":      "Include",  "participant": "Participant",
            "session":      "Session",  "limb":        "Limb",
            "stim_codes":   "Stim codes", "joint_angles": "Joint angles",
            "n_trials":     "N trials",
        }
        for col in all_cols:
            w   = col_widths.get(col, 110)
            lbl = col_labels.get(col, col)
            gc_meta = next((gc for gc in self._s2_group_cols
                            if gc["name"] == col), None)
            if gc_meta and gc_meta["type"] == "between":
                lbl = f"~ {col}"
            self._s2_tree.heading(col, text=lbl,
                command=lambda c=col: self._s2_sort_by(c))
            self._s2_tree.column(col, width=w, minwidth=40, anchor="center")

        self._s2_rebuild_col_buttons()

    def _s2_rebuild_col_buttons(self):
        for w in self._s2_col_buttons_frame.winfo_children():
            w.destroy()
        for gc in self._s2_group_cols:
            name = gc["name"]
            tk.Button(self._s2_col_buttons_frame,
                      text=f"⚙ {name}", relief="groove", padx=4,
                      command=lambda n=name: self._s2_manage_column(n)
                      ).pack(side="left", padx=2)

    def _s2_refresh_tree(self):
        for item in self._s2_tree.get_children():
            self._s2_tree.delete(item)
        for i, row in enumerate(self._s2_rows):
            vals = ["☑" if row.get("include", True) else "☐"]
            for col in ["participant", "session", "limb",
                        "stim_codes", "joint_angles", "n_trials"]:
                vals.append(row.get(col, ""))
            for gc in self._s2_group_cols:
                vals.append(row.get(gc["name"], ""))
            tag = "even" if i % 2 == 0 else "odd"
            self._s2_tree.insert("", "end", iid=str(i),
                                 values=vals, tags=(tag,))
        self._s2_tree.tag_configure("even", background="#f8f8f8")
        self._s2_tree.tag_configure("odd",  background="#ffffff")

    def _s2_update_status(self):
        n_inc = sum(1 for r in self._s2_rows if r.get("include", True))
        n_tot = len(self._s2_rows)
        self._s2_status.config(
            text=f"{n_inc} / {n_tot} sessions included")

    def _s2_set_all_include(self, state: bool):
        for row in self._s2_rows:
            row["include"] = state
        self._s2_refresh_tree()
        self._s2_update_status()

    def _s2_sort_by(self, col):
        items = [(self._s2_tree.set(iid, col), iid)
                 for iid in self._s2_tree.get_children()]
        items.sort(key=lambda x: x[0].lower())
        for i, (_, iid) in enumerate(items):
            self._s2_tree.move(iid, "", i)

    # ─────────────────────────────────────────────────────────────────────────
    # Cell editing
    # ─────────────────────────────────────────────────────────────────────────

    def _s2_on_double_click(self, event):
        region = self._s2_tree.identify_region(event.x, event.y)
        if region != "cell":
            return
        col_id   = self._s2_tree.identify_column(event.x)
        row_id   = self._s2_tree.identify_row(event.y)
        if not row_id:
            return
        col_idx  = int(col_id.lstrip("#")) - 1
        all_cols = list(self._s2_tree["columns"])
        col_name = all_cols[col_idx]
        row_idx  = int(row_id)

        if col_name == "include":
            self._s2_rows[row_idx]["include"] = \
                not self._s2_rows[row_idx].get("include", True)
            self._s2_refresh_tree()
            self._s2_update_status()
            return

        # Only user-defined group columns are editable
        gc_meta = next((gc for gc in self._s2_group_cols
                        if gc["name"] == col_name), None)
        if gc_meta is None:
            return

        self._s2_edit_cell(row_idx, col_name, gc_meta,
                           event.x_root, event.y_root)

    def _s2_edit_cell(self, row_idx, col_name, gc_meta, x_root, y_root):
        """Popup combobox or entry to edit a single cell."""
        allowed = self._s2_group_vals.get(col_name, [])
        current = self._s2_rows[row_idx].get(col_name, "")

        pop = tk.Toplevel(self.root)
        pop.overrideredirect(True)
        pop.geometry(f"+{x_root}+{y_root}")
        pop.grab_set()

        var = tk.StringVar(value=current)
        if allowed:
            cb = ttk.Combobox(pop, textvariable=var, values=allowed,
                              width=20, state="normal")
            cb.pack(padx=4, pady=4)
            cb.focus_set()
            cb.select_range(0, "end")
        else:
            en = ttk.Entry(pop, textvariable=var, width=22)
            en.pack(padx=4, pady=4)
            en.focus_set()
            en.select_range(0, "end")

        def _commit(_e=None):
            val = var.get().strip()
            self._s2_rows[row_idx][col_name] = val
            # For between-subjects: auto-fill same value for same participant
            if gc_meta.get("type") == "between":
                pid = self._s2_rows[row_idx].get("participant", "")
                for r in self._s2_rows:
                    if r.get("participant") == pid and r.get(col_name, "") == "":
                        r[col_name] = val
            # Remember new value
            if val and val not in self._s2_group_vals.get(col_name, []):
                self._s2_group_vals.setdefault(col_name, []).append(val)
                self._s2_group_vals[col_name].sort()
            pop.destroy()
            self._s2_refresh_tree()

        if allowed:
            cb.bind("<Return>", _commit)
            cb.bind("<<ComboboxSelected>>", _commit)
        else:
            en.bind("<Return>", _commit)
        pop.bind("<Escape>", lambda _: pop.destroy())
        pop.bind("<FocusOut>", lambda _: pop.destroy())

    def _s2_on_right_click(self, event):
        region = self._s2_tree.identify_region(event.x, event.y)
        if region != "heading":
            return
        col_id   = self._s2_tree.identify_column(event.x)
        col_idx  = int(col_id.lstrip("#")) - 1
        col_name = list(self._s2_tree["columns"])[col_idx]
        gc_meta  = next((gc for gc in self._s2_group_cols
                         if gc["name"] == col_name), None)
        if gc_meta is None:
            return

        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="Rename column…",
                         command=lambda: self._s2_rename_column(col_name))
        menu.add_command(label="Edit allowed values…",
                         command=lambda: self._s2_manage_column(col_name))
        menu.add_separator()
        if gc_meta["type"] == "between":
            menu.add_command(label="Change to Within-subjects",
                             command=lambda: self._s2_set_col_type(col_name, "within"))
        else:
            menu.add_command(label="Change to Between-subjects",
                             command=lambda: self._s2_set_col_type(col_name, "between"))
        menu.add_separator()
        menu.add_command(label="Delete column",
                         command=lambda: self._s2_delete_column(col_name))
        menu.tk_popup(event.x_root, event.y_root)

    # ─────────────────────────────────────────────────────────────────────────
    # Add / rename / delete group columns
    # ─────────────────────────────────────────────────────────────────────────

    def _s2_add_column(self):
        win = tk.Toplevel(self.root)
        win.title("Add group column")
        win.resizable(False, False)
        win.transient(self.root)

        tk.Label(win, text="Column name:").grid(
            row=0, column=0, sticky="e", padx=8, pady=6)
        v_name = tk.StringVar()
        tk.Entry(win, textvariable=v_name, width=22).grid(
            row=0, column=1, sticky="w", padx=4)

        tk.Label(win, text="Column type:").grid(
            row=1, column=0, sticky="e", padx=8, pady=4)
        v_type = tk.StringVar(value="between")
        tf = tk.Frame(win)
        tf.grid(row=1, column=1, sticky="w")
        tk.Radiobutton(tf, text="Between-subjects  (auto-fills per participant)",
                       variable=v_type, value="between").pack(anchor="w")
        tk.Radiobutton(tf, text="Within-subjects / crossover  (fill each session)",
                       variable=v_type, value="within").pack(anchor="w")

        err = tk.Label(win, text="", fg="red")
        err.grid(row=2, column=0, columnspan=2, padx=8)

        def _ok(_e=None):
            name = v_name.get().strip()
            if not name:
                err.config(text="Name required."); return
            if any(gc["name"] == name for gc in self._s2_group_cols):
                err.config(text="Column already exists."); return
            self._s2_group_cols.append({"name": name, "type": v_type.get()})
            self._s2_group_vals[name] = []
            for row in self._s2_rows:
                row[name] = ""
            self._s2_rebuild_tree_columns()
            self._s2_refresh_tree()
            win.destroy()

        br = tk.Frame(win); br.grid(row=3, column=0, columnspan=2, pady=8)
        tk.Button(br, text="Add",    width=9, command=_ok).pack(side="left", padx=4)
        tk.Button(br, text="Cancel", width=9,
                  command=win.destroy).pack(side="left", padx=4)
        win.bind("<Return>", _ok)
        win.grab_set()

    def _s2_manage_column(self, col_name):
        win = tk.Toplevel(self.root)
        win.title(f"Manage values — {col_name}")
        win.resizable(False, False)
        win.transient(self.root)

        tk.Label(win, text=f"Allowed values for '{col_name}'  "
                           "(double-click to rename, Delete to remove):").pack(
            padx=10, pady=(8, 2), anchor="w")

        lbf = tk.Frame(win); lbf.pack(fill="both", expand=True, padx=10)
        lb  = tk.Listbox(lbf, height=8, width=28, selectmode="single")
        lb.pack(side="left", fill="both", expand=True)
        sb  = ttk.Scrollbar(lbf, command=lb.yview); sb.pack(side="right", fill="y")
        lb.config(yscrollcommand=sb.set)

        def _refill():
            lb.delete(0, "end")
            for v in self._s2_group_vals.get(col_name, []):
                lb.insert("end", v)
        _refill()

        def _add():
            v = simpledialog.askstring("Add value", "New value:", parent=win)
            if v and v.strip():
                self._s2_group_vals.setdefault(col_name, []).append(v.strip())
                self._s2_group_vals[col_name].sort()
                _refill()

        def _del(_e=None):
            sel = lb.curselection()
            if not sel: return
            val = lb.get(sel[0])
            if messagebox.askyesno("Delete", f"Remove '{val}'?", parent=win):
                self._s2_group_vals[col_name].remove(val)
                for row in self._s2_rows:
                    if row.get(col_name) == val:
                        row[col_name] = ""
                _refill(); self._s2_refresh_tree()

        def _rename(_e=None):
            sel = lb.curselection()
            if not sel: return
            old = lb.get(sel[0])
            new = simpledialog.askstring("Rename", f"New name for '{old}':",
                                         initialvalue=old, parent=win)
            if new and new.strip() and new.strip() != old:
                new = new.strip()
                idx = self._s2_group_vals[col_name].index(old)
                self._s2_group_vals[col_name][idx] = new
                for row in self._s2_rows:
                    if row.get(col_name) == old:
                        row[col_name] = new
                _refill(); self._s2_refresh_tree()

        lb.bind("<Double-1>", _rename)
        lb.bind("<Delete>",   _del)

        br = tk.Frame(win); br.pack(pady=6)
        tk.Button(br, text="Add value",      command=_add).pack(side="left", padx=4)
        tk.Button(br, text="Rename selected",command=_rename).pack(side="left", padx=4)
        tk.Button(br, text="Delete selected",command=_del).pack(side="left", padx=4)
        tk.Button(br, text="Close", command=win.destroy).pack(side="left", padx=4)
        win.grab_set()

    def _s2_rename_column(self, old_name):
        new_name = simpledialog.askstring(
            "Rename column", f"New name for '{old_name}':",
            initialvalue=old_name, parent=self.root)
        if not new_name or not new_name.strip() or new_name.strip() == old_name:
            return
        new_name = new_name.strip()
        if any(gc["name"] == new_name for gc in self._s2_group_cols):
            messagebox.showerror("Duplicate",
                f"A column named '{new_name}' already exists.")
            return
        for gc in self._s2_group_cols:
            if gc["name"] == old_name:
                gc["name"] = new_name
        if old_name in self._s2_group_vals:
            self._s2_group_vals[new_name] = self._s2_group_vals.pop(old_name)
        for row in self._s2_rows:
            if old_name in row:
                row[new_name] = row.pop(old_name)
        self._s2_rebuild_tree_columns()
        self._s2_refresh_tree()

    def _s2_delete_column(self, col_name):
        if not messagebox.askyesno("Delete column",
                f"Delete '{col_name}' and all its assignments?",
                parent=self.root):
            return
        self._s2_group_cols = [gc for gc in self._s2_group_cols
                               if gc["name"] != col_name]
        self._s2_group_vals.pop(col_name, None)
        for row in self._s2_rows:
            row.pop(col_name, None)
        self._s2_rebuild_tree_columns()
        self._s2_refresh_tree()

    def _s2_set_col_type(self, col_name, new_type):
        for gc in self._s2_group_cols:
            if gc["name"] == col_name:
                gc["type"] = new_type
        self._s2_rebuild_tree_columns()
        self._s2_refresh_tree()

    # ─────────────────────────────────────────────────────────────────────────
    # Save / load study design
    # ─────────────────────────────────────────────────────────────────────────

    def _s2_save_design(self):
        root_dir = self._s2_deriv_var.get().strip()
        if not root_dir:
            messagebox.showerror("No folder",
                "Set the derivatives folder first.", parent=self.root)
            return
        deriv_dir = (os.path.join(root_dir, "derivatives")
                     if os.path.isdir(os.path.join(root_dir, "derivatives"))
                     else root_dir)
        design = {
            "group_columns": self._s2_group_cols,
            "group_values":  self._s2_group_vals,
            "assignments": [
                {k: v for k, v in row.items() if not k.startswith("_")}
                for row in self._s2_rows
            ],
        }
        path = os.path.join(deriv_dir, "twitch_torque_study_design.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(design, fh, indent=2)
        self._s2_status.config(text=f"💾 Design saved → {os.path.basename(path)}")

    def _s2_load_design(self):
        root_dir  = self._s2_deriv_var.get().strip()
        deriv_dir = (os.path.join(root_dir, "derivatives")
                     if root_dir and os.path.isdir(
                         os.path.join(root_dir, "derivatives"))
                     else root_dir or "")
        path = filedialog.askopenfilename(
            title="Load study design",
            initialdir=deriv_dir or ".",
            filetypes=[("Study design", "twitch_torque_study_design.json"),
                       ("JSON", "*.json")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                design = json.load(fh)
            self._s2_group_cols = design.get("group_columns", [])
            self._s2_group_vals = design.get("group_values", {})
            self._s2_rows       = design.get("assignments", [])
            self._s2_rebuild_tree_columns()
            self._s2_refresh_tree()
            self._s2_update_status()
        except Exception as e:
            messagebox.showerror("Load error", str(e), parent=self.root)

    # ─────────────────────────────────────────────────────────────────────────
    # Build group output files
    # ─────────────────────────────────────────────────────────────────────────

    def _s2_run(self):
        """
        Build two group-level output files:

        1. twitch_torque_group_trials.csv
           One row per trial across all included sessions.
           Prepends participant / session / limb / group design columns.

        2. twitch_torque_group_summary.csv
           One row per participant × session × limb × StimCode × TrialType
           × JointAngle.
           Contains mean ± SD of every numeric metric, plus N and N_valid.
        """
        included = [r for r in self._s2_rows if r.get("include", True)]
        if not included:
            messagebox.showwarning("Nothing included",
                "No sessions are included.", parent=self.root)
            return

        root_dir  = self._s2_deriv_var.get().strip()
        deriv_dir = (os.path.join(root_dir, "derivatives")
                     if os.path.isdir(os.path.join(root_dir, "derivatives"))
                     else root_dir)
        if not os.path.isdir(deriv_dir):
            messagebox.showerror("No folder",
                "Could not locate the derivatives folder.", parent=self.root)
            return

        group_col_names = [gc["name"] for gc in self._s2_group_cols]
        all_frames  = []
        skipped     = []

        for row in included:
            csv_path = row.get("_csv_path", "")
            if not csv_path or not os.path.isfile(csv_path):
                skipped.append(f"{row.get('participant','?')}/{row.get('session','?')} — CSV not found")
                continue
            try:
                df = pd.read_csv(csv_path)
            except Exception as e:
                skipped.append(f"{row.get('participant','?')}: {e}")
                continue
            if df.empty:
                skipped.append(f"{row.get('participant','?')} — empty CSV")
                continue

            # Prepend identity + design columns (right-to-left insertion)
            for gc_name in reversed(group_col_names):
                df.insert(0, gc_name, row.get(gc_name, ""))
            df.insert(0, "Limb",        row.get("limb", ""))
            df.insert(0, "Session",     row.get("session", ""))
            df.insert(0, "Participant", row.get("participant", ""))

            all_frames.append(df)

        if not all_frames:
            messagebox.showerror("No data",
                "No session CSVs could be loaded.\n"
                "Ensure Stage 1 has been completed.", parent=self.root)
            return

        # ── 1. Trial-level file ───────────────────────────────────────────────
        trials_df = pd.concat(all_frames, axis=0, ignore_index=True, sort=False)
        trials_df.insert(trials_df.columns.get_loc("Index")
                         if "Index" in trials_df.columns else 0,
                         "TrialType", trial_type(trials_df))

        id_cols = ["Participant", "Session", "Limb"] + group_col_names
        sort_cols = [c for c in id_cols + ["StimCode", "TrialType",
                                           "JointAngle", "Index"]
                     if c in trials_df.columns]
        trials_df = trials_df.sort_values(sort_cols).reset_index(drop=True)

        trials_path = os.path.join(deriv_dir,
                                   "twitch_torque_group_trials.csv")
        trials_df.to_csv(trials_path, index=False)

        # ── 2. Summary files (mean ± SD) ──────────────────────────────────────
        by_cols = [c for c in id_cols + ["StimCode", "TrialType", "JointAngle"]
                   if c in trials_df.columns]

        # Base: exclude INVALID trials from both summaries
        valid_df = (trials_df[trials_df["Trial_Invalid"].ne("INVALID")]
                    if "Trial_Invalid" in trials_df.columns
                    else trials_df.copy())

        # Clean: also exclude FLAG trials (poor MVC quality)
        clean_df = (valid_df[valid_df["Overall_Quality"].ne("FLAG")]
                    if "Overall_Quality" in valid_df.columns
                    else valid_df.copy())

        metric_cols = _metric_cols_from_df(valid_df)

        def _make_summary(data):
            rows_out = []
            for keys, grp in data.groupby(by_cols, dropna=False):
                if not isinstance(keys, tuple):
                    keys = (keys,)
                row_out = dict(zip(by_cols, keys))
                row_out["N_trials"] = len(grp)
                for mc in metric_cols:
                    col_data = pd.to_numeric(grp[mc], errors="coerce")
                    valid    = col_data.dropna()
                    row_out[f"{mc}_mean"]    = round(float(valid.mean()), 6) if len(valid) else np.nan
                    row_out[f"{mc}_SD"]      = round(float(valid.std()),  6) if len(valid) > 1 else np.nan
                    row_out[f"{mc}_N_valid"] = len(valid)
                rows_out.append(row_out)
            return pd.DataFrame(rows_out)

        # Clean summary — no INVALID, no FLAG
        summary_df   = _make_summary(clean_df)
        summary_path = os.path.join(deriv_dir, "twitch_torque_group_summary.csv")
        summary_df.to_csv(summary_path, index=False)

        # All-flags summary — no INVALID but FLAG rows included
        summary_all_df   = _make_summary(valid_df)
        summary_all_path = os.path.join(deriv_dir, "twitch_torque_group_summary_allflags.csv")
        summary_all_df.to_csv(summary_all_path, index=False)

        # ── Report ────────────────────────────────────────────────────────────
        n_sess   = len(all_frames)
        n_trials = len(trials_df)
        n_summ   = len(summary_df)
        msg = (f"Group analysis complete.\n\n"
               f"Sessions merged:   {n_sess}\n"
               f"Total trials:      {n_trials}\n"
               f"Summary rows:      {n_summ}  "
               f"(participant × session × StimCode × TrialType × JointAngle)\n\n"
               f"Outputs:\n"
               f"  {os.path.basename(trials_path)}\n"
               f"  {os.path.basename(summary_path)}  ← clean (no INVALID / FLAG)\n"
               f"  {os.path.basename(summary_all_path)}  ← includes flagged MVCs\n\n"
               f"Saved to:\n{deriv_dir}")
        if skipped:
            msg += f"\n\nSkipped ({len(skipped)}):\n" + "\n".join(skipped)
        messagebox.showinfo("Done", msg, parent=self.root)
        self._s2_status.config(
            text=f"✅ {n_trials} trials · {n_summ} summary rows → {deriv_dir}")
        if hasattr(self, '_log'):
            self._log(f"✅ Group trial CSV: {trials_path}")
            self._log(f"✅ Group summary (clean): {summary_path}")
            self._log(f"✅ Group summary (all flags): {summary_all_path}")
