# Twitch Torque Analyser 1.2.1

A fix to 1.2.0's export log. Analysis results are unchanged.

## Saving could fail with "dict contains fields not in the fieldnames: None"

1.2.0 widens the study's export log (`twitch_torque_export_log.csv`) when a
recording is saved, so that rows written by older versions sit under the new
columns. Versions before 1.2.0 appended rows without checking the header, so
when an analysis setting was added between versions, some rows are longer
than the header. Reading such a log back failed, and since the log is written
last, the save was reported as failed (and the file was not marked complete
in the queue) even though its trials CSV, summaries, figures and provenance
record had already been written.

- The log is now read by position. Values beyond the header are kept, under
  columns named `unlabelled_1`, `unlabelled_2` and so on, and every old row
  is kept.
- If the log still cannot be updated, the export completes and says so (in
  the message after saving and in the log pane, and as a note in the update
  report) instead of reporting a save error.

Tests: `tests/test_export_log.py` (fails on 1.2.0 with the error above).
