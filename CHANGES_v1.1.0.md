# Twitch Torque Analyser v1.1.0 — changes from v1.0.3

Built from v1.0.3.

At a glance:

| # | Change | Why it matters |
|---|---|---|
| 1 | Voluntary activation rewritten | Control-twitch pairing was assumed, not checked |
| 2 | Signal-flip default fixed | Suggested the wrong polarity on 8 of 35 real files |
| 3 | File queue brought to MEP parity | Long paths were unreadable and unscrollable |
| 4 | Re-run from saved sessions | Migrates old analyses without re-marking anything |
| 5 | Arrow keys + auto-placed draggable markers | Two clicks and a mouse trip per trial, times a few hundred |
| 6 | Filter on by default | It did nothing unless you went and turned it on |
| 7 | Queue filter row | Status / Type / Find were all missing |

Changes 1 and 2 alter numbers. The rest are ergonomics, except 4, which is
how you get existing outputs onto the new schema.

Each behavioural change is isolated in its own module so the original can
still be diffed against.

## 1. Voluntary activation (`twitch_torque/exporter_va_v2.py`)

`app._get_write_outputs()` now returns `exporter_va_v2.write_outputs`.
The original `exporter.py` is still present and unmodified; revert the one
import line in `app.py` (~line 52) to go back to it.

The VA formula itself is unchanged and was correct:

    VA (%) = (1 - SIT / RTT) x 100

What changed is everything around it.

**Control-twitch pairing is now verified, not assumed.** The original took
trial `i+1` as the resting twitch with no checks. It must now be a real
resting twitch (no MVC onset marked), not flagged INVALID, and fall within
`VA_CONTROL_GAP_MIN_S` to `VA_CONTROL_GAP_MAX_S` of the MVC **offset**.

**Invalid trials can no longer act as the denominator.** Previously a
rejected resting twitch still drove VA for the preceding MVC, and Stage 2
could not catch it because the problem sat on a different row.

**Out-of-range VA is flagged** in a new `VA_Warning` column (<0% or >100%).

**The plateau ratio is exported as a number** (`Plateau_Ratio`). The original
computed it and then discarded it, keeping only the warning string.

**A plateau-corrected VA is exported** (`VA_percent_corrected`):

    VA_corr (%) = (1 - SIT x (T_at_Stim / T_peak_MVC) / RTT) x 100

Report it alongside the uncorrected value, not instead of it, and say which
one you used.

New columns: `VA_percent_corrected`, `VA_Warning`, `VA_Control_Index`,
`VA_Control_Gap`, `VA_Gap_Reference`, `T_at_Stim`, `Plateau_Ratio`.

`Overall_Quality` is computed identically to v1.0.3 so a diff of the two
CSVs isolates the VA changes only.

### Thresholds

Set from 145 interpolated MVC trials across three participants of the development dataset, where the
observed MVC-offset-to-control interval ran 1.82 to 8.42 s (median 4.66,
protocol target 5 s):

    VA_CONTROL_GAP_MIN_S  = 1.0
    VA_CONTROL_GAP_MAX_S  = 12.0
    VA_FALLBACK_GAP_MAX_S = 15.0    # only when MVC_Offset was never marked

Check `VA_Gap_Reference` on real output. If many trials read
`stim (MVC offset unmarked)`, the gap check is running in its weaker
fallback mode and the fix is in the marking, not the threshold.

## 2. Signal polarity (`twitch_torque/flip_polarity_v2.py`)

`app._auto_flip_if_needed` now delegates to `flip_polarity_v2`.

The old rule suggested a flip only when **both** the 0.5 s baseline was
negative **and** |min| > |max|. On files whose contractions reach 200-300 Nm,
that baseline is a few Nm of transducer offset, and because it was ANDed it
could veto an unambiguous peak ratio.

Measured on 35 files: the old default pointed the wrong way on **8**, always
on a genuinely inverted file. The v2 rule scored **35/35**, no regressions.

Changes: excursion is measured from the overall median rather than raw
min/max; the excursion comparison decides on its own when decisive; the
baseline is demoted to a tiebreaker used only when the two excursions are
within `AMBIGUOUS_RATIO` (default 1.2); and the dialog now shows its
reasoning.

`AUTO_APPLY_WHEN_DECISIVE` (default `False`) skips the prompt on decisive
calls. That would have removed 34 of 35 dialogs on the sample above.

## 3. File queue tree (`twitch_torque/tk_compat.py`, `app.py`)

Brought to parity with the MEP-CMAP Analyser's queue.

**The path column no longer stretches.** This was the substantive bug.
`stretch=True` made the column exactly as wide as the space left over, so the
columns never totalled more than the widget and the horizontal scrollbar had
nothing to scroll to. A path longer than the column was unreadable, and since
these are BIDS paths inside a cloud-synced tree, the part that identifies the file
is at the end, which is the part that got cut. Now fixed-width, with
`_fit_path_column()` sizing it to the paths actually present, measured in the
widget's own font.

Also: sort arrows on the active heading; Shift+MouseWheel horizontal scroll
(with X11 Button-6/7 attempted rather than assumed, because Windows Tk refuses
that bind at construction and would stop the window being built); a "Modified"
column showing source mtime next to "Last processed"; move up/down exposed in
the context menu; and menu labels that carry consequences ("keeps your marks"
against "discards your marks").

`tk_compat.bind_context_menu` replaces the raw `<Button-3>` bind. Aqua
delivers right-click as Button-2, so on a Mac the old menu never opened.

New: `DatasetSession.move_up/move_down/reset_file`. The app's own move
methods duplicated this logic and now delegate to it.

"Reset & reprocess from scratch" confirms first and names what is lost. It
clears the queue's link to the saved session but leaves the session JSON on
disk, so a reset made by mistake is recoverable by hand.

## 4. Re-run from saved sessions

Three new modules, ported in spirit from mep_cmap but adapted.

`reprocess_currency.py` (pure) classifies outputs as current, behind or
absent against the current schema. Immediately relevant: every CSV written by
the v1.0.3 exporter is BEHIND by exactly the seven new VA columns.

`reprocess.py` (pure) resolves a saved session to today's paths and channels.
Simpler than MEP's on purpose: mep_cmap records the analysed channel as both
a name and an index, and most of its logic arbitrates between them when they
disagree. The twitch session records the name only, so that conflict cannot
arise and is not modelled. Path relocation and channel renames are handled. A
channel that is simply absent is refused rather than guessed, because a run
against the wrong signal completes and produces numbers that look reasonable.

`reprocess_runner.py` replays a session headlessly. `SessionReplay` carries
only the attributes the exporter reads, rather than building a
`TwitchInspectorWindow`: a batch of three hundred files would otherwise open
and close three hundred Tk windows, and the stand-in is the honest
description of what the exporter actually depends on. Marks are matched by
stim TIMESTAMP, not array index, so a session survives a different stim-code
subset; a timestamp with no match today is dropped and counted, not guessed.

PNGs are off for re-runs. The figure rendering goes through the inspector's
own overlay methods, which the stand-in does not have. The numbers are the
point of a re-run; figures can be regenerated by opening a single file.

Wired into the queue context menu as "Re-run selected from saved session" and
"Re-run whole dataset from saved sessions", with a progress dialog and a
report listing skipped files first, since those are the ones that still need
a person.

### Column rename

`VA_Control_Gap_s` is now `VA_Control_Gap`. Its unit-mapped header was
`VA_Control_Gap (s)`, so stripping the suffix gave a name that did not match
the schema and the currency check reported a phantom missing column. If you
exported anything with an earlier v2 build, that header has changed.

## 5. Inspector: arrow keys and auto-placed markers
(`twitch_torque/inspector_interaction.py`)

A study is a few hundred trials, and each one needed the mouse to travel to a
button and back, then two deliberate clicks to place marks that were usually
going in roughly the same place anyway.

**Left/Right step trials** (PageUp/PageDown do the same). Bound on the
inspector window rather than globally. The handler stands down when focus is
in a text widget, because the joint-angle box needs the arrows to move the
caret; clicking the plot returns focus so they start working again.

**Each trial gets provisional marks on arrival**, drawn DOTTED. Dragging one,
or left/right clicking as before, confirms it and it turns solid. Nothing is
auto-confirmed: a provisional mark is a starting position, not an answer, and
the dotted/solid distinction puts that on the screen rather than in a log.

The existing resting-twitch detector refuses superimposed twitches, and
rightly so: it looks for a departure from a quiet baseline, and on an MVC the
baseline is a contraction that is itself moving. `_autoplace_superimposed()`
handles those separately, referencing the plateau in the 50 ms before the
stimulus, and finds MVC onset/offset by walking outward to a 5% crossing.

**Dragging is additive.** A press only becomes a drag when it lands within
`DRAG_TOL_PX` (8 px) of a marker that is already there; otherwise it places a
mark exactly as it always did. Three things it handles that would otherwise
bite:

- The matplotlib toolbar vetoes the grab, so panning does not drag markers.
- Motion moves only the grabbed line. A full redraw per motion event would
  re-plot thousands of samples and recompute the metrics dozens of times a
  second; everything downstream recomputes once, on release.
- An onset dragged past its offset is treated as a slip and the offset is
  pushed along, rather than producing an inverted window.

An "Auto-place markers" checkbox next to the nav buttons turns it off.

Not yet validated on real data: the superimposed twitch-onset heuristic uses
a 3 SD threshold against plateau noise. Unlike the MVC marks there is no
obvious visual anchor to check it against, so it is worth eyeballing a few
trials. If it is consistently early or late, the threshold is one line in
`_autoplace_superimposed`.

## 6. Filter on by default (`twitch_torque/filters.py`)

The filter previously did nothing until the analyst opened Configure filter.
It now defaults to the same settings that dialog has always opened with: a
50 Hz low-pass, 2nd-order Butterworth, no notch. Twitch torque is a
mechanical signal an order of magnitude slower than that, so everything above
is transducer and mains noise, and leaving it off was not a neutral choice.

The function cannot be built at start-up, because every cutoff is relative to
Nyquist and the sampling rate is not known until a file is open. So the
SETTINGS are the default and the callable is built at load time.

**Cancelling the dialog now clears the settings as well as the callable.**
Previously only the callable was cleared. With the loader rebuilding the
callable from settings whenever it is missing, leaving the settings in place
would have quietly re-applied the filter the analyst had just switched off.

Three near-duplicate copies of the filter-building logic (the inspector's
live re-filter, the preview dialog, and the headless re-run) now share one
implementation. They agreed, but only by coincidence.

Verified at 5 kHz: a 5 Hz component survives at 0.9999 amplitude, 500 Hz at
0.0001.

## 7. Queue filter row

The MEP queue has three filter controls and this one had none, so all three
were added rather than only the file-type one:

- **Status**, **Type**, **Find**, combining with AND.
- Type lists only the extensions actually present, so it never offers a
  format this study does not contain. If the current selection stops existing
  after a refresh it resets to All rather than hiding every row.
- Find matches the whole path, not just the basename, so a subject or session
  folder name finds its files even when the filename does not carry it.
- A count reads "showing 12 of 35" whenever rows are hidden. A filtered queue
  that looks like the whole queue is how a file gets forgotten.
- One Clear button resets all three, because clearing them separately leaves
  rows hidden by whichever one was forgotten.

## Build

    pyinstaller twitch_torque.spec

Spec updated: output name follows twitch_torque/version.py, and every new module added to
`hiddenimports` (`exporter_va_v2`, `flip_polarity_v2`, `tk_compat`,
`filters`, `inspector_interaction`, `reprocess`, `reprocess_currency`,
`reprocess_runner`).

Also added: `spike2_smr` and `neo`, which were never listed. They were
probably being picked up by static analysis, but `neo` is imported inside a
function inside a `try`, which is the arrangement most likely to be missed,
and .smr reading depends on it.

## Tests

    python test_exporter_va_v2.py         # synthetic, no data needed
    python test_reprocess_pure.py         # pure, no data needed
    python test_reprocess_runner.py       # synthetic end-to-end re-run
    python test_inspector_interaction.py  # headless, no window
    python test_queue_filter.py           # headless

(In 1.2.0 these became pytest tests under `tests/`; the read-only
diagnostic scripts written while investigating are not part of the
package.)

## Known issues, not addressed here

- `Peak` is the max over the whole onset-to-offset window, so a post-stimulus
  voluntary surge can be picked up instead of the twitch.
- Baseline windows are inconsistent across the codebase: 50 ms (superimposed),
  1000 ms (resting), 500 ms (auto-detect), 100 ms (MVC). The 1000 ms one can
  overlap the MVC relaxation tail, which would inflate VA.
- `VA_SUBMAXIMAL_THRESHOLD` is used only for `MVC_Submaximal_Flag` and has
  nothing to do with VA. Misleading name.
- The submaximal reference maximum is per-file, so not comparable across
  sessions.
- Stage 2 globs `twitch_torque_*_trials.csv`, which matches the v2 prefix
  `twitch_torque_va2_`. Do not write both exporters into the same derivatives
  folder or every trial is counted twice.
