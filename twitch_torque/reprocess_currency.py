"""
twitch_torque.reprocess_currency
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Which files' outputs are behind the current trial schema.

Ported from mep_cmap.reprocess_currency. Directly relevant here: switching
from exporter.py to exporter_va_v2.py ADDED columns (VA_percent_corrected,
VA_Warning, VA_Control_Index, VA_Control_Gap_s, VA_Gap_Reference, T_at_Stim,
Plateau_Ratio), so every trials CSV written by the old exporter is BEHIND.

Two things it deliberately does NOT do.

It does not append the missing columns. They are derived from the signal and
the saved marks, not from the old numbers, so producing them IS the re-run;
writing a value in without recomputing would be inventing data.

It does not say anything about correctness. A file can carry every current
column and still hold a VA of 140%. This is a coverage check. Plausibility is
a separate question and wants separate machinery -- here, VA_Warning.

Pure: headers in, verdicts out. The caller supplies the current schema, which
keeps this module free of the exporter import and means the answer follows
CSV_COLUMN_ORDER automatically rather than a list here that would drift.
"""

from __future__ import annotations

#: Outputs carry every current column.
CURRENT = "current"
#: Outputs exist but predate one or more current columns.
BEHIND = "behind"
#: No trials CSV at all -- never exported, or the output has been lost.
ABSENT = "absent"


def missing_columns(header, current_columns):
    """Current columns this file does not have, in schema order.

    Schema order rather than sorted, so a report reads the way the trials
    file does and a run of adjacent additions is recognisable as one change.

    Compared on the BARE column name, with any " (unit)" suffix stripped,
    because the exporter renames columns through UNIT_MAP on the way out:
    the CSV says "Peak (Nm)" where the schema says "Peak".
    """
    def _bare(c):
        s = str(c).strip()
        return s.split(" (")[0].strip() if " (" in s else s

    have = {_bare(c) for c in (header or ())}
    return [c for c in (current_columns or ()) if _bare(c) not in have]


def classify(header, current_columns):
    """CURRENT, BEHIND or ABSENT for one file.

    ``header`` is None when no trials CSV was found. That is ABSENT rather
    than BEHIND: nothing was produced at all, which is a different situation
    from output that exists and is old, and the two want different handling.
    """
    if header is None:
        return ABSENT
    return BEHIND if missing_columns(header, current_columns) else CURRENT
