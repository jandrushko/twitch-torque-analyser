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

import numpy as np

from . import angles as A


class AnglesMixin:
    """Mixed into TwitchInspectorWindow."""

    #: Group positions confirmed in this run, [(center, label)], so the next
    #: file's dialog starts from the names just given. Positions in the
    #: channel's own units; only a suggestion, the dialog still asks.
    _position_memory: list = []

    # ── State ────────────────────────────────────────────────────────────────

    def _init_angles(self, saved_channel=None):
        names = list(self.channel_data.keys())
        if saved_channel is not None:
            ch = saved_channel if saved_channel in names else None
        else:
            ch = A.find_position_channel(names, exclude=(self.torque_channel,))
        self.angle_channel = ch
        self._compute_positions()

    def _compute_positions(self):
        self.joint_positions = {}
        self.position_groups = []
        ch = self.angle_channel
        if not ch or ch not in getattr(self, '_raw_channels', self.channel_data):
            return
        src = getattr(self, '_raw_channels', self.channel_data)
        fs = float(getattr(self.channel_data, 'fs', {}).get(ch, self.fs))
        t0 = float(getattr(self.channel_data, 't_start', {}).get(ch, 0.0))
        val, jit = A.positions_at(src[ch], fs, t0, self.times)
        self.joint_positions = {i: float(v) for i, v in enumerate(val) if np.isfinite(v)}
        self._position_jitter = jit
        self.position_groups = A.group_positions(val, jit)

    def angles_need_review(self) -> bool:
        """True unless every group already has one label of its own."""
        g = self.position_groups
        if len(g) < 2:
            return False
        if A.disagreements(g, self.joint_angles):
            return True
        labels = [self.joint_angles.get(x['members'][0]) for x in g]
        return len(set(labels)) != len(labels)

    # ── Suggestions ──────────────────────────────────────────────────────────

    def _suggestions(self, default):
        sug = A.suggest_labels(self.position_groups, self.joint_angles, default)
        used = {s for s in sug if s}
        mem = AnglesMixin._position_memory
        for k, g in enumerate(self.position_groups):
            if sug[k] or not mem:
                continue
            c, lab = min(mem, key=lambda m: abs(m[0] - g['center']))
            if lab not in used:
                sug[k] = lab
                used.add(lab)
        return sug

    # ── Dialog ───────────────────────────────────────────────────────────────

    def open_angle_dialog(self, default_label, known_labels):
        """Name each position group; Apply relabels every trial in it."""
        groups = self.position_groups
        win = tk.Toplevel(self.window)
        win.title('Joint angle from position')
        win.transient(self.window)
        unit = f"on '{self.angle_channel}'"

        tk.Label(win, justify='left', wraplength=560, text=(
            f'{len(groups)} joint position(s) found {unit} (position in the '
            f'{A.POSITION_WINDOW_S:g} s before each stimulus). Give each '
            'position its joint angle. Apply sets it on every trial at that '
            'position; trials can still be changed one at a time afterwards.'
        )).grid(row=0, column=0, columnspan=3, sticky='w', padx=10, pady=(10, 6))

        dis = A.disagreements(groups, self.joint_angles)
        if dis:
            lines = ', '.join(f'trial {m + 1} ({a or "none"}, others: {b})'
                              for m, a, b in dis[:8])
            more = f' and {len(dis) - 8} more' if len(dis) > 8 else ''
            tk.Label(win, justify='left', wraplength=560, fg='#b26b00', text=(
                f'⚠ Labelled differently from the rest of their position: '
                f'{lines}{more}.')).grid(row=1, column=0, columnspan=3,
                                         sticky='w', padx=10, pady=(0, 6))

        sug = self._suggestions(default_label)
        values = sorted(set(known_labels) | {s for s in sug if s}
                        | {l for l in self.joint_angles.values() if l})
        vars_ = []
        n_all = len(self.times)
        for k, g in enumerate(groups):
            r = 2 + k
            n = len(g['members'])
            desc = (f'Position {k + 1}:  {n} trial{"s" if n != 1 else ""}  at '
                    f'{g["center"]:.2f}  ({g["lo"]:.2f} to {g["hi"]:.2f})')
            tk.Label(win, text=desc).grid(row=r, column=0, sticky='w', padx=10)
            v = tk.StringVar(value=sug[k] or '')
            ttk.Combobox(win, textvariable=v, values=values, width=10).grid(
                row=r, column=1, padx=6, pady=2)
            note = ''
            if n <= max(1, n_all // 20):
                trials = ', '.join(str(m + 1) for m in g['members'])
                note = f'⚠ only trial {trials}: between positions? Check it.'
            tk.Label(win, text=note, fg='#b26b00').grid(row=r, column=2, sticky='w')
            vars_.append(v)

        msg = tk.Label(win, text='', fg='#c62828')
        warned = []
        msg.grid(row=3 + len(groups), column=0, columnspan=3, sticky='w', padx=10)

        def _apply():
            names = [v.get().strip() for v in vars_]
            given = [n for n in names if n]
            if len(set(given)) != len(given) and not warned:
                # Asked once: press Apply again to merge them on purpose.
                warned.append(True)
                msg.config(text='Two positions have the same angle. Press '
                                'Apply again only if they really are one angle.')
                return
            for g, name in zip(groups, names):
                if not name:
                    continue
                for m in g['members']:
                    self.joint_angles[m] = name
                AnglesMixin._position_memory = [
                    x for x in AnglesMixin._position_memory if x[1] != name
                ] + [(g['center'], name)]
            existing = set(self.angle_box['values'])
            self.angle_box['values'] = sorted(existing | set(given))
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
            self.angle_channel = None if ch == 'None' else ch
            self._compute_positions()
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

    def position_text(self, i) -> str:
        v = self.joint_positions.get(i)
        return '' if v is None else f' · pos {v:.2f}'
