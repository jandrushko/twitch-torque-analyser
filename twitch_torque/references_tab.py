"""
twitch_torque.references_tab
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The References tab and the Settings dialog.

Mixed into TwitchTorqueApp.
"""

from __future__ import annotations
import os
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from . import references as _ref
from . import settings as _set


class ReferencesMixin:

    # ── Tab ──────────────────────────────────────────────────────────────

    def _build_references_tab(self, parent):
        nb = ttk.Notebook(parent)
        nb.pack(fill='both', expand=True, padx=8, pady=8)

        refs = ttk.Frame(nb)
        guid = ttk.Frame(nb)
        nb.add(refs, text='  Citations  ')
        nb.add(guid, text='  Guidance  ')

        self._build_citations(refs)
        self._build_guidance(guid)

        bar = tk.Frame(parent)
        bar.pack(fill='x', padx=8, pady=(0, 8))
        tk.Button(bar, text="⚙  Settings…",
                  command=self._open_settings).pack(side='left')
        tk.Button(bar, text="💾  Export references & guidance…",
                  command=self._export_references).pack(side='left', padx=6)
        tk.Label(bar, fg="#777", font=("TkDefaultFont", 8),
                 text="Details were checked against published sources. "
                      "Verify against the primary source before citing."
                 ).pack(side='left', padx=12)

    def _scrolled_text(self, parent):
        frm = tk.Frame(parent)
        frm.pack(fill='both', expand=True)
        txt = tk.Text(frm, wrap='word', padx=14, pady=10,
                      font=("TkDefaultFont", 10), relief='flat',
                      background="#fcfcfc")
        sb = ttk.Scrollbar(frm, orient='vertical', command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        txt.tag_configure('h', font=("TkDefaultFont", 11, "bold"),
                          spacing1=12, spacing3=4)
        txt.tag_configure('cite', font=("TkDefaultFont", 10))
        txt.tag_configure('doi', foreground="#1565c0", underline=True,
                          font=("TkDefaultFont", 9))
        txt.tag_configure('label', foreground="#777",
                          font=("TkDefaultFont", 9))
        txt.tag_configure('hint', foreground="#777", spacing3=8,
                          font=("TkDefaultFont", 9, "italic"))
        txt.tag_configure('unverified', foreground="#d9534f",
                          font=("TkDefaultFont", 9, "italic"))
        txt.tag_configure('note', foreground="#444", lmargin1=18, lmargin2=18,
                          spacing3=6)
        txt.tag_configure('basis', foreground="#777",
                          font=("TkDefaultFont", 9, "italic"),
                          lmargin1=18, lmargin2=18, spacing3=10)
        txt.tag_configure('body', lmargin1=18, lmargin2=18, spacing3=4)
        return txt


    def _add_link(self, txt, label, url, tag_id):
        """Insert *label* as a clickable link to *url*.

        Tk has no link widget, so this is a per-link tag with its own
        bindings. The tag must be unique, or every link in the widget would
        open whichever URL was bound last.

        The text widget is disabled to stop editing, which does not affect
        tag bindings: clicks still arrive.
        """
        import webbrowser

        tag = f"link_{tag_id}"
        start = txt.index('end-1c')
        txt.insert('end', label, ('doi', tag))
        txt.tag_add(tag, start, txt.index('end-1c'))

        def _open(_e=None):
            try:
                webbrowser.open_new_tab(url)
            except Exception:
                pass

        txt.tag_bind(tag, '<Button-1>', _open)
        txt.tag_bind(tag, '<Enter>',
                     lambda _e: txt.configure(cursor='hand2'))
        txt.tag_bind(tag, '<Leave>',
                     lambda _e: txt.configure(cursor=''))

        def _copy(_e=None):
            txt.clipboard_clear()
            txt.clipboard_append(url)
        txt.tag_bind(tag, '<Button-3>', _copy)
        txt.tag_bind(tag, '<Button-2>', _copy)   # right-click on macOS

    def _build_citations(self, parent):
        txt = self._scrolled_text(parent)
        txt.insert('end',
                   "Click a DOI or PMID to open it. Right-click to copy the "
                   "link.\n", 'hint')
        for r in _ref.REFERENCES:
            txt.insert('end', f"{r['topic']}\n", 'h')
            txt.insert('end',
                       f"{r['authors']} ({r['year']}). {r['title']}. "
                       f"{r['journal']}, {r['locator']}.\n", 'cite')
            if r.get('doi'):
                txt.insert('end', "doi: ", 'label')
                self._add_link(txt, r['doi'], _ref.doi_url(r),
                               f"{r['key']}_doi")
                if r.get('pmid'):
                    txt.insert('end', "    PMID: ", 'label')
                    self._add_link(txt, str(r['pmid']), _ref.pubmed_url(r),
                                   f"{r['key']}_pmid")
                txt.insert('end', "\n")
            else:
                txt.insert('end',
                           "DOI not verified — look it up before citing\n",
                           'unverified')
            txt.insert('end', f"{r['note']}\n", 'note')
        txt.configure(state='disabled')

    def _build_guidance(self, parent):
        txt = self._scrolled_text(parent)
        for g in _ref.GUIDANCE:
            txt.insert('end', f"{g['heading']}\n", 'h')
            txt.insert('end', f"{g['body']}\n", 'body')
            txt.insert('end', f"Basis: {g['basis']}\n", 'basis')
        txt.configure(state='disabled')

    def _export_references(self):
        p = filedialog.asksaveasfilename(
            parent=self.root, defaultextension='.txt',
            initialfile='twitch_torque_references.txt',
            filetypes=[('Text', '*.txt')])
        if not p:
            return
        try:
            with open(p, 'w', encoding='utf-8') as fh:
                fh.write(_ref.as_plain_text())
                fh.write("\n\n")
                fh.write(_set.provenance_text())
            self._log(f"💾 References exported → {os.path.basename(p)}")
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc), parent=self.root)

    # ── Settings dialog ──────────────────────────────────────────────────

    def _open_settings(self):
        win = tk.Toplevel(self.root)
        win.title("Settings")
        win.transient(self.root)
        win.geometry("860x640")

        tk.Label(win, anchor='w', fg="#333",
                 font=("TkDefaultFont", 10, "bold"),
                 text="Settings marked ANALYSIS change which trials are "
                      "included or how metrics are computed."
                 ).pack(anchor='w', padx=14, pady=(14, 2))
        tk.Label(win, anchor='w', fg="#777", justify='left',
                 font=("TkDefaultFont", 9), wraplength=820,
                 text="Those values are written into the metric definitions "
                      "file beside every trials CSV, so the settings used "
                      "travel with the data. Set them before you look at "
                      "group results, not after."
                 ).pack(anchor='w', padx=14, pady=(0, 8))

        canvas = tk.Canvas(win, highlightthickness=0, background="#fcfcfc")
        sb = ttk.Scrollbar(win, orient='vertical', command=canvas.yview)
        inner = tk.Frame(canvas, background="#fcfcfc")
        inner.bind('<Configure>',
                   lambda _e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.create_window((0, 0), window=inner, anchor='nw')
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side='left', fill='both', expand=True, padx=(14, 0))
        sb.pack(side='right', fill='y', padx=(0, 14))

        vars_ = {}
        last_group = None
        for s in _set.SETTINGS:
            if s.group != last_group:
                tk.Label(inner, text=s.group, anchor='w', fg="#2196F3",
                         background="#fcfcfc",
                         font=("TkDefaultFont", 10, "bold")
                         ).pack(fill='x', pady=(14, 2))
                last_group = s.group

            row = tk.Frame(inner, background="#fcfcfc")
            row.pack(fill='x', pady=(6, 0))

            cur = _set.get(s.key)
            if s.kind == 'bool':
                v = tk.BooleanVar(value=bool(cur))
                tk.Checkbutton(row, text=s.label, variable=v,
                               background="#fcfcfc", anchor='w'
                               ).pack(side='left')
            else:
                v = tk.StringVar(value=str(cur))
                tk.Label(row, text=s.label, width=42, anchor='w',
                         background="#fcfcfc").pack(side='left')
                tk.Entry(row, textvariable=v, width=10).pack(side='left')
            vars_[s.key] = v

            if s.affects_analysis:
                tk.Label(row, text="ANALYSIS", fg="#d9534f",
                         background="#fcfcfc",
                         font=("TkDefaultFont", 8, "bold")
                         ).pack(side='left', padx=8)
            tk.Label(row, text=f"(default {s.default})", fg="#999",
                     background="#fcfcfc", font=("TkDefaultFont", 8)
                     ).pack(side='left', padx=4)

            tk.Label(inner, text=s.note, fg="#666", justify='left',
                     background="#fcfcfc", wraplength=760, anchor='w',
                     font=("TkDefaultFont", 8)
                     ).pack(fill='x', padx=(18, 0))

        def _apply():
            bad = []
            for key, v in vars_.items():
                try:
                    _set.set_value(key, v.get())
                except Exception:
                    bad.append(_set.BY_KEY[key].label)
            if bad:
                messagebox.showerror(
                    "Invalid value",
                    "Could not read:\n  " + "\n  ".join(bad),
                    parent=win)
                return
            try:
                p = _set.save(self.derivatives_path.get())
            except _set.SettingsError as exc:
                messagebox.showerror(
                    "Settings not saved",
                    f"The settings are in force for this session, but {exc}.\n\n"
                    "They will not be restored next time.", parent=win)
                p = ""
            changed = _set.changed_from_default()
            self._log("⚙  Settings applied"
                      + (f" ({len(changed)} non-default)" if changed else "")
                      + (f", saved → {os.path.basename(p)}" if p else ""))
            win.destroy()

        def _defaults():
            if not messagebox.askyesno(
                    "Restore defaults?",
                    "Reset every setting to its default value?",
                    default='no', parent=win):
                return
            for s in _set.SETTINGS:
                _set.set_value(s.key, s.default)
                vars_[s.key].set(s.default if s.kind == 'bool'
                                 else str(s.default))

        bar = tk.Frame(win)
        bar.pack(side='bottom', fill='x', pady=10)
        tk.Button(bar, text="Apply & save", command=_apply, width=14,
                  bg='#4caf50', fg='white',
                  font=('TkDefaultFont', 9, 'bold')).pack(side='left', padx=14)
        tk.Button(bar, text="Restore defaults", command=_defaults,
                  width=16).pack(side='left')
        tk.Button(bar, text="Cancel", command=win.destroy,
                  width=10).pack(side='left', padx=6)
