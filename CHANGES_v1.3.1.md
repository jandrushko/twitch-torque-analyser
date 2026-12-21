# Twitch Torque Analyser 1.3.1

Results are unchanged from 1.3.0, so outputs made by 1.3.0 still count as up
to date in the analysis audit.

## Settings from an earlier version are named, not warned about

A study whose settings were saved before 1.2.0 holds
`baseline_threshold`, a setting 1.2.0 replaced. Opening it showed a warning,
"Some study settings not applied", with the line
`baseline_threshold: not a setting in this version (ignored)`, which said
neither what the setting had been nor whether anything was lost.

Now it says what replaced it and what the saved value had decided, as
information rather than a warning:

> Superimposed baseline threshold (Nm) = 20.0: replaced in 1.2.0 by
> On-contraction level (fraction of range). It chose only which view a
> stimulus opened in and where the provisional marks went, so no result
> depends on it.

Open Settings and click Apply & save to rewrite the file without it, and the
message stops. A saved entry this version has never had, or a value it
cannot apply, is still a warning. The browser edition shows the same.

## Outputs of 1.3.0 stay up to date

The analysis audit counted only outputs stamped with the running version as
up to date, so any release would have reported every study made by the one
before as needing an update, even with no result changed. A release now lists
the versions whose outputs it writes identically (`version.SAME_OUTPUTS_AS`);
for 1.3.1 that is 1.3.0.

## The queue is not rewritten when nothing changed

- Opening a study saved its queue (`twitch_torque_dataset_session.json`)
  with a new `last_modified` every time, so the file changed on each opening
  (and OneDrive synced it again; the browser edition listed it as written).
  An unchanged queue is now left as it is.
- A recording analysed in the same second as it was last modified showed as
  Stale on the next opening, because the time it was processed is kept to
  the second and was compared with the file's exact time. Only a
  modification in a later second counts now. (Seen only in tests, where a
  recording is made and analysed at once; it made the browser edition's
  tests fail now and then.)

## How it was checked

- New tests: a settings file from before 1.2.0 loads with no problems, the
  non-default values applied and the retired entries named with their
  replacements; every retired setting names a current one; outputs stamped
  1.3.0 are up to date and 1.2.1 are not; an unchanged queue is not
  rewritten and a changed one is; the same-second rule. 109 passed.
- The browser edition's tests, which had failed about one run in five,
  passed 30 runs in a row against this version.
