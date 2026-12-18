# Twitch Torque Analyser 1.3.0

The analysis core no longer needs a window, so the same code can run in a
web browser (the browser edition, twitch-torque-web). Results are unchanged:
the desktop app works exactly as in 1.2.1.

## What moved

| New module | What it holds | Was in |
|---|---|---|
| `inspector_model.py` | The inspector without a window: trial state, marks, provisional (auto-placed) marks, the on-contraction rule, joint angles from a position channel, the filter and channel switch, and the session format | `inspector.py`, `inspector_interaction.py`, `inspector_angles.py` |
| `workflow.py` | Where a recording's outputs go, the stimulus list from the ticked codes, the saved-session payload and reading it back | `app.py` |
| `group.py` | Stage 2: finding trials CSVs, the study design, and the group trial and summary files | `stage2.py` |
| `overlay_record.py` | The inspector's overlays (marks, peak, RFD lines, MVC annotations) recorded as data, so the browser draws them from the same code as the desktop | new |

The desktop windows now only draw and ask: `TwitchInspectorWindow` is the
model plus Tk, `Stage2Mixin` calls `group.py`, and the app calls
`workflow.py`.

Two real fixes came out of this:

- The per-file summaries imported the Stage 2 tab (and with it Tk) to find
  the metric columns, so no export could have run without Tk. They now use
  `group.py`.
- A recording whose session was saved with **no filter** reopened with the
  filter of the file opened before it (the 50 Hz low-pass default, at first),
  because an empty filter was read as "nothing saved". The marks were made on
  the unfiltered signal, so reviewing them again showed a different trace,
  and finishing again exported filtered metrics. It now reopens unfiltered.
  "Update to this version" was not affected: it always used the saved filter.
- On macOS and Linux, updating a session saved on Windows wrote its outputs
  into a new folder named `sub-XXX\ses-YYY` (one folder, with a backslash in
  its name) beside the originals, instead of over them: the session stores
  its output folder with Windows' separator. Either separator now works.
  Found by the browser edition, which met the same paths.

## How it was checked

- The 1.2.1 inspector window and the new model, given each of the 15
  sessions of the development dataset, visited every trial from scratch and
  again from the saved marks: all 1,644 marks, the provisional flags, the
  viewed trials and the saved sessions are identical.
- Updating those 15 sessions with 1.2.1 and with 1.3.0 gives byte-identical
  trials CSVs, summaries and definitions (47 files).
- New tests (`tests/test_web_core.py`): the web modules import, and a full
  export runs, with Tk blocked as in the browser; the model places the same
  marks as the window; recorded overlays match what matplotlib draws; the
  workflow and group functions.
