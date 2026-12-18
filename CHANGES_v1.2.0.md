# Twitch Torque Analyser v1.2.0 — changes from v1.1.0

At a glance:

| # | Change | Changes numbers? |
|---|---|---|
| 1 | Metric corrections (RFD windows, EMD clock, Stage 2 grouping) | Yes: RFD, EMD, Stage 2 |
| 2 | Pre-twitch ramp check in VA points (`PreTwitch_VA_Error`) | No: a note only |
| 3 | Joint angle from a position channel (`JointPosition`) | Only where labels were wrong |
| 4 | Audit trail: provenance record, session history, audit report | No |
| 5 | Update older analyses to this version | Recomputes from saved marks |
| 6 | Inspector: overview strip, wheel zoom, keyboard nudge | No |
| 7 | Exact Rust text parser; one filter implementation; dead code removed | No |

## 1. Metric corrections

- **RFD** windows end at onset + X ms, measured from the torque at onset. A
  window that reaches past the peak is blank (it was cut short at the peak,
  so 0–100/150/200 ms were identical in 217 of 298 trials).
- **EMD** and every stimulus-relative window use the torque channel's own
  start time (0.1 ms after the event clock in a 6-channel 5 kHz file).
- **Stage 2** groups by TrialType (resting / superimposed) as well as
  StimCode, and does not average the VA audit columns or JointPosition.
- Every channel is read at its own sampling rate and clock (a `.smr` can
  mix rates).
- Thresholds that were fixed in Nm (on-contraction 20 Nm, noise floor
  0.5 Nm) are now fractions of the recording's own range, so they suit any
  muscle and dynamometer. They choose the view and the provisional marks;
  no exported number depends on them.

## 2. Pre-twitch ramp check

`PreTwitch_Slope` is fitted over the 400 ms of plateau before a
superimposed twitch. `PreTwitch_VA_Error` converts it into the VA points it
would add if the ramp continued through the twitch; above 4 points
(setting) VA_Warning carries a note. Overall_Quality is unchanged.

## 3. Joint angle from a position channel

A position channel (name containing pos/angle/gonio/joint, or chosen in the
inspector) is read before each stimulus and the stimuli are grouped by
position. If the labels do not match the groups, a dialog asks for one
angle per position and flags trials that disagree with their group or sit
between positions. `JointPosition` is exported in the channel's own units.

## 4. Audit trail

- `<recording>_twitch_torque_provenance.json` beside each trials CSV:
  version, time with UTC offset, analyst, mode (interactive / update from
  version X), library versions, recording SHA-256, channel, polarity,
  filter, every analysis setting with "changed from default", counts of
  confirmed / unconfirmed / never-viewed marks, and the SHA-256 of the
  trials CSV as written.
- Session JSON: `tool_version`, `analyst` and a `history` of every save
  (with the number of marks changed since the previous save) and update.
  Fields written by other programs are kept.
- Trials CSV: `Marks_Unconfirmed` (auto-placed marks nobody confirmed,
  including those from Auto-detect, which are now provisional too) and
  `Trial_Viewed`. Sessions saved before 1.2.0 did not record either, and
  say "not recorded".
- Export log: version, mode, analyst and recording SHA-256 per export; an
  older log is widened in place.
- Figures carry version, time, analyst and whether the marks were
  confirmed in the corner.
- Results tab: an "Analysis audit" section and **Write audit report…**,
  which saves `twitch_torque_audit.csv` (one row per recording, optionally
  checking that each recording is unchanged since export).
- Settings: **Analyst name or initials** (blank uses the login name).

## 5. Updating older analyses

Right-click in the queue: **Update selected / whole dataset to v1.2.0**.
Each file is re-analysed from its saved marks (never changed) and every
output is rewritten: trials CSV, both summary CSVs (previously left as they
were), figures (optional; previously never regenerated) and the provenance
record. The dialog shows which versions the sessions were saved by and the
report lists each file's previous version. A saved filter that cannot be
applied now stops the file instead of writing unfiltered results.

Checked on the 15 reference sessions: every column the previous version
wrote is identical; only the two audit columns are added.

## 6. Inspector

- Overview strip: ±10 s of torque on the recording's full scale, the
  working view boxed, and "ON A CONTRACTION" / "At rest" in its title.
- Mouse wheel zooms time about the pointer (Shift: torque).
  Shift+←/→ nudges the active marker one sample (Ctrl+Shift: ten); Tab
  swaps onset/offset; the active marker is drawn thicker.
- Zoom and pan drags no longer also place a marker. The MVC view keeps its
  zoom across a drag or nudge.

## 7. Internals

- The Rust text parser is a line-for-line port of the Python reader and
  gives bit-identical numbers (the previous one differed on 94% of
  samples); a bad sample now raises instead of truncating the channel.
- One filter implementation, with invalid settings refused rather than
  silently ignored.
- Dead code removed; one-off analysis scripts moved out of the package; all tests run
  under pytest; the build spec is checked against the package.

## 8. Failures that used to be silent

- **Study settings are loaded again.** Settings saved in the Settings tab
  go to `twitch_torque_settings.json` in the derivatives folder, but were
  never read back, so after a restart a study ran on the defaults. They are
  now applied when the study is opened, and the log lists every
  non-default value. Saved values that cannot be applied are listed, and an
  unreadable settings file, or one that cannot be saved, is reported.
- **An unreadable queue file is kept, not overwritten.** It was treated as
  "no queue", and the new empty queue was saved over it. It is now moved
  aside (`.unreadable-<time>`) and the analyst is told.
- A failed queue save, and a definitions file that cannot be written, are
  reported instead of ignored. Queue and settings files are written
  atomically.
- Neo's "Units Nm can not be converted" message is filtered at its logger
  (the previous filter targeted Python warnings and never matched).
