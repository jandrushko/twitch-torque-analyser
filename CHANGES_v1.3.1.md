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

## How it was checked

- New tests: a settings file from before 1.2.0 loads with no problems, the
  non-default values applied and the retired entries named with their
  replacements; every retired setting names a current one; outputs stamped
  1.3.0 are up to date and 1.2.1 are not. 107 passed.
