"""
twitch_torque.inspector_angles
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Joint angle from a position channel, for the inspector (see angles.py).

On opening, if the recording has a position channel, the position before
every stimulus is read and the stimuli are grouped by it. When the joint
angle labels do not already match those groups one-to-one (a new file, a
trial whose label disagrees with its group, a stimulus between positions)
a dialog shows the groups and asks for one name per group. Nothing is
relabelled without the analyst pressing Apply.
"""

from __future__ import annotations
import tkinter as tk
from tkinter import ttk



class AnglesMixin:
    """Mixed into TwitchInspectorWindow: the dialog and the bar's controls.
    The positions, groups and suggestions are inspector_model.AnglesState."""

    # ── Dialog ───────────────────────────────────────────────────────────────

    def open_angle_dialog(self, default_label, known_labels):
        """Name each position group; Apply relabels every trial in it."""
        info = self.angle_dialog_info(default_label, known_labels)
        groups = info['groups']
        win = tk.Toplevel(self.window)
        win.title('Joint angle from position')
        win.transient(self.window)
        unit = f"on '{info['channel']}'"

        tk.Label(win, justify='left', wraplength=560, text=(
            f'{len(groups)} joint position(s) found {unit} (position in the '
            f'{info["window_s"]:g} s before each stimulus). Give each '
            'position its joint angle. Apply sets it on every trial at that '
            'position; trials can still be changed one at a time afterwards.'
        )).grid(row=0, column=0, columnspan=3, sticky='w', padx=10, pady=(10, 6))

        dis = info['disagreements']
        if dis:
            lines = ', '.join(f'trial {m + 1} ({a or "none"}, others: {b})'
                              for m, a, b in dis[:8])
            more = f' and {len(dis) - 8} more' if len(dis) > 8 else ''
            tk.Label(win, justify='left', wraplength=560, fg='#b26b00', text=(
                f'⚠ Labelled differently from the rest of their position: '
                f'{lines}{more}.')).grid(row=1, column=0, columnspan=3,
                                         sticky='w', padx=10, pady=(0, 6))

        vars_ = []
        for k, g in enumerate(groups):
            r = 2 + k
            n = g['n']
            desc = (f'Position {k + 1}:  {n} trial{"s" if n != 1 else ""}  at '
                    f'{g["center"]:.2f}  ({g["lo"]:.2f} to {g["hi"]:.2f})')
            tk.Label(win, text=desc).grid(row=r, column=0, sticky='w', padx=10)
            v = tk.StringVar(value=g['suggestion'])
            ttk.Combobox(win, textvariable=v, values=info['values'], width=10).grid(
                row=r, column=1, padx=6, pady=2)
            note = f"⚠ {g['note']}" if g['note'] else ''
            tk.Label(win, text=note, fg='#b26b00').grid(row=r, column=2, sticky='w')
            vars_.append(v)

        msg = tk.Label(win, text='', fg='#c62828')
        warned = []
        msg.grid(row=3 + len(groups), column=0, columnspan=3, sticky='w', padx=10)

        def _apply():
            names = [v.get().strip() for v in vars_]
            # Two groups with one name are refused once: pressing Apply again
            # merges them on purpose.
            if not self.apply_angle_names(names, allow_duplicates=bool(warned)):
                warned.append(True)
                msg.config(text='Two positions have the same angle. Press '
                                'Apply again only if they really are one angle.')
                return
            existing = set(self.angle_box['values'])
            self.angle_box['values'] = sorted(existing | {n for n in names if n})
            win.destroy()
            self._draw(preserve=True)

        bar = tk.Frame(win)
        bar.grid(row=4 + len(groups), column=0, columnspan=3, pady=10)
        tk.Button(bar, text='Apply', width=10, command=_apply).pack(side='left', padx=6)
        tk.Button(bar, text='Not now', width=10, command=win.destroy).pack(side='left')
        win.grab_set()
        return win

    # ── Bar widgets ──────────────────────────────────────────────────────────

    def _build_angle_controls(self, bar, default_label, known_labels):
        tk.Label(bar, text='Position channel:').pack(side='left', padx=(8, 4))
        self.angle_ch_var = tk.StringVar(value=self.angle_channel or 'None')
        box = ttk.Combobox(bar, textvariable=self.angle_ch_var, width=12,
                           values=['None'] + [c for c in self.channel_data
                                              if c != self.torque_channel],
                           state='readonly')
        box.pack(side='left')

        def _changed(*_):
            ch = self.angle_ch_var.get()
            self.set_angle_channel(None if ch == 'None' else ch)
            self._draw(preserve=True)

        self.angle_ch_var.trace_add('write', _changed)
        tk.Button(bar, text='Angles from position…',
                  command=lambda: self._open_angles_if_any(default_label, known_labels),
                  ).pack(side='left', padx=(4, 12))

    def _open_angles_if_any(self, default_label, known_labels):
        from tkinter import messagebox
        if not self.position_groups:
            messagebox.showinfo(
                'Joint angle from position',
                'Choose a position channel first. No position could be read '
                'before the stimuli on the one selected.', parent=self.window)
            return
        self.open_angle_dialog(default_label, known_labels)

