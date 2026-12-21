# Twitch Torque Analyser

A desktop application for analysing evoked twitch torque and voluntary
activation from dynamometer recordings. It reads CED Spike2 files (`.smr`, or
`.txt` exports), lets you mark each twitch and maximal voluntary contraction
(MVC) in an interactive inspector, and exports per-trial metrics in a
BIDS-style derivatives folder.

## What it measures

Per evoked twitch (resting or superimposed on an MVC):

- peak torque, baseline, time to peak, electromechanical delay
- half and full relaxation time, full width at half maximum, area under the curve
- rate of torque development over fixed windows from onset (0–30 … 0–200 ms)

Per MVC with a superimposed twitch:

- voluntary activation by the interpolated twitch technique,
  VA = (1 − SIT / RTT) × 100, with the control (resting) twitch paired and
  checked automatically, plus a plateau-corrected VA
- pre- and post-stimulus peak torque, MVC rate of torque development,
  plateau ratio, a submaximal-effort flag, and a check of whether the
  torque was still ramping before the twitch (expressed in VA points)

Every column is defined in `twitch_torque_metric_definitions.txt`, written
with the outputs.

## Features

- **Inspector**: an overview strip shows whether each stimulus landed on a
  contraction; automatic provisional marks (dotted until you confirm them);
  drag, click, wheel zoom and one-sample keyboard nudging for placement.
- **Joint angle from a position channel**: stimuli are grouped by the
  dynamometer's position output and named once per group, with mismatched
  labels flagged.
- **Batch processing** from a study folder, with a queue, filters and a
  results overview; group summaries (Stage 2).
- **Update older analyses** to the current version from their saved marks:
  every output is regenerated, the marks are never changed.
- **Audit trail** for supervision: each export records the tool version,
  time, analyst, recording checksum, settings, and which marks were confirmed
  or never viewed; a study-wide audit report lists it all, one row per
  recording.

## Install and run

Python 3.10 or later.

```
pip install .
twitch-torque
```

or, from a checkout, `pip install -r requirements.txt` then
`python -m twitch_torque`.

### Optional: fast text-export reader (Rust)

Spike2 `.txt` exports are read by Python, or by a compiled Rust reader that
gives identical numbers several times faster. To build it (needs
[Rust](https://rustup.rs)):

```
pip install ./spike2_parser
```

On Windows, `build_rust_extension.bat` does the same. The tool uses it
automatically when it is installed.

### Windows executable

`pyinstaller twitch_torque.spec` builds a standalone application.

## Tests

```
pip install -e ".[dev]"
python -m pytest tests
```

The inspector tests need a display (on Linux CI they run under `xvfb-run`).

## Versions

See `CHANGES_v1.3.1.md`, `CHANGES_v1.3.0.md`, `CHANGES_v1.2.1.md`, `CHANGES_v1.2.0.md` and `CHANGES_v1.1.0.md`.

## Licence

GPL-3.0-or-later. See `LICENSE` and `NOTICE`.

## Citation

See `CITATION.cff`.
