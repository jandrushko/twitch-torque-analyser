"""
Does a removal from the file queue survive closing and reopening the tool?

Mimics the real flow: add files by walking a raw folder, remove one, save,
load fresh (as a restart does), then re-scan the raw folder the way the
Refresh / auto-scan path does.

Run:  python test_exclusion_persistence.py
"""
import os, tempfile, shutil
from twitch_torque.dataset_session import DatasetSession

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


def rescan(ds, raw):
    """Mirrors app._queue_refresh_from_raw. Keep the two in step."""
    _DATA_EXTS = (".txt", ".smr")
    for root_dir, _, files in os.walk(raw):
        for fn in sorted(files):
            if fn.lower().endswith(_DATA_EXTS):
                full = os.path.join(root_dir, fn)
                if not ds.is_excluded(full):
                    ds.add_file(full)


def build(tmp):
    raw = os.path.join(tmp, "rawdata")
    deriv = os.path.join(tmp, "rawdata", "derivatives")
    os.makedirs(os.path.join(raw, "sub-001"), exist_ok=True)
    os.makedirs(deriv, exist_ok=True)
    paths = []
    for n in ("sub-001_a.smr", "sub-001_b.smr", "sub-001_c.smr"):
        p = os.path.join(raw, "sub-001", n)
        open(p, "wb").write(b"x")
        paths.append(p)
    return raw, deriv, paths


def scenario(label, raw_as_given):
    """One open/remove/close/reopen cycle. *raw_as_given* is the rawdata
    path as the app has it, which is not always canonical."""
    tmp = tempfile.mkdtemp(prefix="tt_excl_")
    try:
        raw, deriv, paths = build(tmp)
        given = raw_as_given(raw)

        # ── Session 1: scan, then remove one file ────────────────────────
        ds = DatasetSession.load_or_create(deriv)
        rescan(ds, given)
        check(f'[{label}] scan finds 3', len(ds.files), 3)

        victim = next(f for f in ds.files if f.basename == "sub-001_b.smr")
        ds.excluded_paths.add(victim.path)
        ds.remove_file(victim.id)
        ds.save()
        check(f'[{label}] 2 left after removal', len(ds.files), 2)

        # ── Session 2: restart ───────────────────────────────────────────
        ds2 = DatasetSession.load_or_create(deriv)
        check(f'[{label}] reload keeps 2 files', len(ds2.files), 2)
        check(f'[{label}] reload keeps exclusion',
              len(ds2.excluded_paths), 1)

        # ── Refresh / auto-scan: does the removed file come back? ────────
        rescan(ds2, given)
        names = sorted(f.basename for f in ds2.files)
        check(f'[{label}] removed file stays gone after rescan',
              names, ["sub-001_a.smr", "sub-001_c.smr"])
        return names
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


print("=== canonical path (what a folder browser gives you) ===")
scenario("canonical", lambda raw: raw)

print("=== trailing separator ===")
scenario("trailing sep", lambda raw: raw + os.sep)

print("=== forward slashes (as stored in JSON / typed by hand) ===")
scenario("fwd slashes", lambda raw: raw.replace("\\", "/"))

print("=== different case (Windows paths are case-insensitive) ===")
scenario("case", lambda raw: raw.upper() if os.name == "nt" else raw)


# ── The real-world bug: a folder sweep resurrected removed files ─────────
# The queue and the exclusion list must stay disjoint. A file cannot both
# be in the work list and have been removed from it.
print("\n=== add-folder must not resurrect removed files ===")
tmp = tempfile.mkdtemp(prefix="tt_excl2_")
try:
    raw, deriv, paths = build(tmp)
    ds = DatasetSession.load_or_create(deriv)
    rescan(ds, raw)
    victim = next(f for f in ds.files if f.basename == "sub-001_b.smr")
    vpath = victim.path
    ds.exclude(vpath)
    ds.remove_file(victim.id)
    ds.save()

    # Simulate the old Add-folder behaviour: append without checking.
    ds.add_file(vpath)
    ds.save()
    both = [f for f in ds.files if ds.is_excluded(f.path)]
    check("reproduces the inconsistent state", len(both), 1)

    # The repair honours the removal.
    ds2 = DatasetSession.load_or_create(deriv)
    dropped = ds2.reconcile_exclusions()
    check("repair drops the resurrected entry", len(dropped), 1)
    check("repair leaves the rest alone", len(ds2.files), 2)
    check("nothing is in both lists afterwards",
          [f for f in ds2.files if ds2.is_excluded(f.path)], [])
    check("the exclusion itself survives", ds2.is_excluded(vpath), True)

    # Repair is idempotent.
    check("second repair is a no-op", ds2.reconcile_exclusions(), [])

    # With no exclusions at all it must not touch the queue.
    ds3 = DatasetSession.load_or_create(deriv)
    ds3.excluded_paths = set()
    n = len(ds3.files)
    check("no exclusions means no repair", ds3.reconcile_exclusions(), [])
    check("queue untouched", len(ds3.files), n)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n=== RESULT ===")
print("ALL CHECKS PASSED" if not fails
      else "FAILURES:\n  " + "\n  ".join(fails))

if fails and __name__ == '__main__':
    raise SystemExit(1)
