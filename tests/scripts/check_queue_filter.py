"""
Headless tests for the queue filter row and the default filter.

Run:  python test_queue_filter.py
"""
import tkinter as tk
from twitch_torque.app import TwitchTorqueApp, QUEUE_FILTER_ALL
from twitch_torque.dataset_session import FileEntry
from twitch_torque.filters import DEFAULT_FILTER_SETTINGS, build_filter_fn

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


class Stub(TwitchTorqueApp):
    """Only the filter machinery, no window."""
    def __init__(self, root):
        self._qf_status = tk.StringVar(master=root, value=QUEUE_FILTER_ALL)
        self._qf_type   = tk.StringVar(master=root, value=QUEUE_FILTER_ALL)
        self._qf_text   = tk.StringVar(master=root, value="")


root = tk.Tk()
root.withdraw()
s = Stub(root)

smr = FileEntry(path=r'D:\study\sub-001\ses-1\sub-001_ses-1_limb-left.smr')
txt = FileEntry(path=r'D:\study\sub-002\ses-2\sub-002_ses-2_limb-right.txt')

# Nothing set: everything shows.
check('unfiltered shows smr', s._queue_row_visible(smr, '⏳ In progress', 'SMR'), True)
check('unfiltered shows txt', s._queue_row_visible(txt, '✅ Complete', 'TXT'), True)

# Type filter.
s._qf_type.set('SMR')
check('type SMR keeps smr', s._queue_row_visible(smr, '⏳ In progress', 'SMR'), True)
check('type SMR hides txt',  s._queue_row_visible(txt, '✅ Complete', 'TXT'), False)
s._qf_type.set(QUEUE_FILTER_ALL)

# Status filter.
s._qf_status.set('✅ Complete')
check('status hides in-progress', s._queue_row_visible(smr, '⏳ In progress', 'SMR'), False)
check('status keeps complete',    s._queue_row_visible(txt, '✅ Complete', 'TXT'), True)
s._qf_status.set(QUEUE_FILTER_ALL)

# Find matches anywhere in the path, not just the basename.
s._qf_text.set('sub-002')
check('find by subject', s._queue_row_visible(txt, '✅ Complete', 'TXT'), True)
check('find excludes others', s._queue_row_visible(smr, '⏳ In progress', 'SMR'), False)
s._qf_text.set('SES-1')
check('find is case-insensitive', s._queue_row_visible(smr, '⏳ In progress', 'SMR'), True)
s._qf_text.set('  ')
check('whitespace-only find is no filter',
      s._queue_row_visible(smr, '⏳ In progress', 'SMR'), True)

# Filters combine with AND.
s._qf_text.set('sub-001')
s._qf_type.set('TXT')
check('AND: subject matches but type does not',
      s._queue_row_visible(smr, '⏳ In progress', 'SMR'), False)

# Clear resets all three.
s._queue_filter_clear()
check('clear resets status', s._qf_status.get(), QUEUE_FILTER_ALL)
check('clear resets type',   s._qf_type.get(),   QUEUE_FILTER_ALL)
check('clear resets find',   s._qf_text.get(),   "")
check('cleared shows again',
      s._queue_row_visible(smr, '⏳ In progress', 'SMR'), True)

# An app with no filter row at all must not filter anything out.
bare = Stub.__new__(Stub)
check('missing controls mean no filtering',
      bare._queue_row_visible(smr, 'anything', 'SMR'), True)

print('ALL CHECKS PASSED' if not fails
      else 'FAILURES:\n  ' + '\n  '.join(fails))
root.destroy()

if fails and __name__ == '__main__':
    raise SystemExit(1)
