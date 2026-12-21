"""
twitch_torque.dataset_session
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Persistent dataset-level session state for multi-file processing.

A DatasetSession tracks a queue of source files, their processing status,
and shared analysis settings.

One dataset_session.json lives at the derivatives root and acts as the
single source of truth for what has been processed and what remains.

Cloud-storage compatibility
---------------------------
All file paths are stored in the JSON as paths **relative to the JSON file
itself**.  On load they are resolved back to absolute paths using the actual
on-disk location of the JSON.  This means the entire study folder can live on
OneDrive / Dropbox / Google Drive / a network share and open correctly on any
machine, even when the mount-point or drive letter differs between computers.

Internal rule:
  _to_rel(abs_path, anchor_dir)  → relative path string stored in JSON
  _to_abs(rel_path, anchor_dir)  → absolute path resolved on this machine

Both helpers are no-ops for empty strings.
"""

from __future__ import annotations
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# ── Status constants ──────────────────────────────────────────────────────────
STATUS_NOT_STARTED  = "not_started"
STATUS_IN_PROGRESS  = "in_progress"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_COMPLETE     = "complete"
STATUS_STALE        = "stale"

STATUS_LABELS = {
    STATUS_NOT_STARTED:  "⏳ Not started",
    STATUS_IN_PROGRESS:  "🔄 In progress",
    STATUS_NEEDS_REVIEW: "⚠️  Needs review",
    STATUS_COMPLETE:     "✅ Complete",
    STATUS_STALE:        "🔁 Stale",
}

STATUS_COLOURS = {
    STATUS_NOT_STARTED:  "#888888",
    STATUS_IN_PROGRESS:  "#f0a500",
    STATUS_NEEDS_REVIEW: "#d9534f",
    STATUS_COMPLETE:     "#5cb85c",
    STATUS_STALE:        "#8b6914",
}


# ── Path portability helpers ──────────────────────────────────────────────────

def _to_rel(abs_path: str, anchor_dir: str) -> str:
    """
    Convert *abs_path* to a path relative to *anchor_dir*.

    Uses forward slashes in the stored string so the JSON is readable on
    every OS.  Falls back to the original string if conversion fails (e.g.
    different drive letters on Windows where relpath raises ValueError).
    """
    if not abs_path or not anchor_dir:
        return abs_path
    try:
        rel = os.path.relpath(abs_path, anchor_dir)
        return rel.replace("\\", "/")
    except ValueError:
        # Different drives on Windows — store absolute as fallback.
        return abs_path.replace("\\", "/")


def _to_abs(rel_or_abs: str, anchor_dir: str) -> str:
    """
    Resolve a stored path back to an absolute path on this machine.

    If the stored value is already absolute (fallback from a different-drive
    save) it is returned unchanged after normalisation.
    """
    if not rel_or_abs or not anchor_dir:
        return rel_or_abs
    # os.path.isabs handles both Unix /... and Windows C:\... / C:/...
    if os.path.isabs(rel_or_abs):
        return os.path.normpath(rel_or_abs)
    return os.path.normpath(os.path.join(anchor_dir, rel_or_abs))


def _path_key(p: str) -> str:
    """Canonical comparison key for a filesystem path.

    Two strings can name the same file and still differ: 'D:/study/a.smr'
    against 'D:\\study\\a.smr', a trailing separator on the root, or
    'D:\\Study' against 'D:\\study' on Windows, where the filesystem does not
    care about case but Python's `in` does.

    Comparing raw strings meant a removed file reappeared on the next scan,
    and a case difference in the rawdata root duplicated every OTHER file as
    well, because the duplicate check missed too.

    normcase does the platform-appropriate thing: on Windows it folds case
    AND converts forward slashes to backslashes; on POSIX it is a no-op,
    which is correct, because there 'A.smr' and 'a.smr' really are two files.
    """
    if not p:
        return ""
    return os.path.normcase(os.path.normpath(p))


# ── FileEntry dataclass ───────────────────────────────────────────────────────

@dataclass
class FileEntry:
    """One source file in the dataset queue."""
    path:             str
    id:               str             = field(default_factory=lambda: str(uuid.uuid4())[:8])
    label:            str             = ""
    status:           str             = STATUS_NOT_STARTED
    last_processed:   Optional[str]   = None
    derivatives_json: Optional[str]   = None   # absolute path on this machine
    stim_codes:       list            = field(default_factory=list)
    torque_channel:   str             = ""
    marker_source:    str             = ""
    notes:            str             = ""

    @property
    def basename(self) -> str:
        return os.path.basename(self.path)

    def mark_in_progress(self):
        self.status = STATUS_IN_PROGRESS

    def mark_complete(self):
        self.status = STATUS_COMPLETE
        self.last_processed = datetime.now().isoformat(timespec="seconds")

    def check_stale(self) -> bool:
        if self.status != STATUS_COMPLETE or not self.last_processed:
            return False
        try:
            mtime     = os.path.getmtime(self.path)
            processed = datetime.fromisoformat(self.last_processed).timestamp()
            # last_processed is kept to the second, so a recording modified
            # earlier in that second looked modified after it. Only a later
            # second counts.
            if int(mtime) > int(processed):
                self.status = STATUS_STALE
                return True
        except (OSError, ValueError):
            pass       # recording missing or unreadable date: not stale
        return False

    def to_dict(self, anchor_dir: str = "") -> dict:
        """
        Serialise to a JSON-safe dict.

        All paths are stored **relative to anchor_dir** (the directory that
        contains the dataset JSON file).  If anchor_dir is empty the absolute
        paths are stored as-is (backward-compatible behaviour).
        """
        def _rel(p):
            return _to_rel(p, anchor_dir) if (p and anchor_dir) else (p or "")

        return {
            "id":               self.id,
            "path":             _rel(self.path),
            "label":            self.label,
            "status":           self.status,
            "last_processed":   self.last_processed,
            "derivatives_json": _rel(self.derivatives_json) if self.derivatives_json else None,
            "stim_codes":       self.stim_codes,
            "torque_channel":   self.torque_channel,
            "marker_source":    self.marker_source,
            "notes":            self.notes,
        }

    @classmethod
    def from_dict(cls, d: dict, anchor_dir: str = "") -> "FileEntry":
        """
        Deserialise from a dict, resolving stored relative paths back to
        absolute paths using *anchor_dir* (the directory of the JSON file).
        """
        def _abs(p):
            return _to_abs(p, anchor_dir) if (p and anchor_dir) else (p or "")

        raw_dj = d.get("derivatives_json")
        return cls(
            path             = _abs(d.get("path", "")),
            id               = d.get("id", str(uuid.uuid4())[:8]),
            label            = d.get("label", ""),
            status           = d.get("status", STATUS_NOT_STARTED),
            last_processed   = d.get("last_processed"),
            derivatives_json = _abs(raw_dj) if raw_dj else None,
            stim_codes       = d.get("stim_codes", []),
            torque_channel   = d.get("torque_channel", ""),
            marker_source    = d.get("marker_source", ""),
            notes            = d.get("notes", ""),
        )


# ── DatasetSession ────────────────────────────────────────────────────────────

class DatasetFileError(Exception):
    """The dataset file exists but cannot be read."""

    def __init__(self, path, exc):
        super().__init__(f"{path}: {exc}")
        self.path = path


class DatasetSession:
    """
    Top-level dataset state — persisted as twitch_torque_dataset_session.json
    at the derivatives root.

    All paths inside the JSON are stored relative to the JSON file so the
    entire study folder is portable across machines / cloud mount-points.
    """

    FILENAME = "twitch_torque_dataset_session.json"
    #: Called with a message when a save fails (set by the app).
    on_error = None
    SCHEMA   = "2.0"   # bumped from 1.0 to signal relative-path format

    def __init__(self, derivatives_root: str = ""):
        self.derivatives_root: str             = derivatives_root
        self.created:          str             = datetime.now().isoformat(timespec="seconds")
        self.last_modified:    str             = self.created
        self.files:            list[FileEntry] = []
        self.shared_settings:  dict            = {}
        self.excluded_paths:   set             = set()   # absolute on this machine
        self.load_warning:     str             = ""
        self.save_error:       str             = ""

    # ── Internal helpers ──────────────────────────────────────────────────────

    @property
    def _deriv_dir(self) -> str:
        """Resolved absolute path to the derivatives directory."""
        if os.path.basename(self.derivatives_root).lower() == "derivatives":
            return self.derivatives_root
        candidate = os.path.join(self.derivatives_root, "derivatives")
        if os.path.isdir(candidate):
            return candidate
        return candidate

    @property
    def json_path(self) -> str:
        return os.path.join(self._deriv_dir, self.FILENAME)

    # ── Counts ────────────────────────────────────────────────────────────────

    @property
    def n_total(self) -> int:
        return len(self.files)

    @property
    def n_complete(self) -> int:
        return sum(1 for f in self.files if f.status == STATUS_COMPLETE)

    # ── Persistence ───────────────────────────────────────────────────────────

    def save(self) -> bool:
        """
        Write the dataset session JSON.

        Every path stored in the file is **relative to the JSON file's
        directory** so the study folder is portable between machines.
        """
        anchor = self._deriv_dir   # all paths relative to here

        # excluded_paths stored as relative paths
        rel_excluded = [_to_rel(p, anchor) for p in self.excluded_paths if p]

        data = {
            "schema_version":  self.SCHEMA,
            "created":         self.created,
            "last_modified":   None,
            # NOTE: derivatives_root is intentionally NOT stored — it is
            # always inferred from the JSON file's own location on load.
            "shared_settings": self.shared_settings,
            "excluded_paths":  rel_excluded,
            "files":           [f.to_dict(anchor_dir=anchor) for f in self.files],
        }
        # Nothing changed since the file was written: leave it as it is.
        # Rewriting it only to move last_modified on made every opening of a
        # study a change to its queue (synced again by OneDrive; reported as
        # written by the browser edition).
        try:
            with open(self.json_path, encoding="utf-8") as fh:
                on_disk = json.load(fh)
        except (OSError, ValueError):
            on_disk = None
        if isinstance(on_disk, dict) and dict(on_disk, last_modified=None) == data:
            self.last_modified = on_disk.get("last_modified") or self.last_modified
            return True
        self.last_modified = datetime.now().isoformat(timespec="seconds")
        data["last_modified"] = self.last_modified
        try:
            os.makedirs(self._deriv_dir, exist_ok=True)
            tmp = self.json_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
            os.replace(tmp, self.json_path)
            return True
        except OSError as exc:
            # Every caller would otherwise carry on as if the queue were
            # saved. The app sets on_error to tell the analyst.
            self.save_error = f"could not save {self.json_path}: {exc}"
            if DatasetSession.on_error is not None:
                DatasetSession.on_error(self.save_error)
            return False

    @classmethod
    def load(cls, derivatives_root: str) -> "Optional[DatasetSession]":
        """
        Load from disk, resolving all stored relative paths to absolute paths
        using the JSON file's actual on-disk location as the anchor.
        """
        obj = cls(derivatives_root)

        candidates = [
            obj.json_path,
            os.path.join(derivatives_root, cls.FILENAME),
        ]
        for candidate in candidates:
            if not os.path.isfile(candidate):
                continue
            try:
                with open(candidate, encoding="utf-8") as fh:
                    data = json.load(fh)

                # The anchor for relative-path resolution is the directory
                # that actually contains the JSON on this machine.
                anchor = os.path.dirname(os.path.abspath(candidate))

                # Update derivatives_root to match the JSON's real location
                # (handles cloud mount-point differences automatically).
                obj.derivatives_root = anchor

                obj.created         = data.get("created",       obj.created)
                obj.last_modified   = data.get("last_modified", obj.last_modified)
                obj.shared_settings = data.get("shared_settings", {})

                # Resolve excluded paths back to absolute
                obj.excluded_paths = set(
                    _to_abs(p, anchor)
                    for p in data.get("excluded_paths", [])
                    if p
                )

                schema = data.get("schema_version", "1.0")
                if schema == "1.0":
                    # Legacy: paths were stored absolute — load as-is but warn
                    obj.files = [
                        FileEntry.from_dict(d, anchor_dir="")
                        for d in data.get("files", [])
                    ]
                else:
                    # v2.0+: paths are relative to anchor
                    obj.files = [
                        FileEntry.from_dict(d, anchor_dir=anchor)
                        for d in data.get("files", [])
                    ]

                # Check staleness (file modified since last processing)
                for fe in obj.files:
                    fe.check_stale()

                return obj
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                raise DatasetFileError(candidate, exc) from exc

        return None

    @classmethod
    def load_or_create(cls, derivatives_root: str) -> "DatasetSession":
        """Load the study's queue, or start one.

        An unreadable file (half-synced, edited by hand) is moved aside, not
        overwritten: starting a fresh queue and saving it over the old file
        would erase the study's statuses and exclusions without a word.
        ``load_warning`` then says what happened, for the app to show.
        """
        try:
            obj = cls.load(derivatives_root)
        except DatasetFileError as exc:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = f"{exc.path}.unreadable-{stamp}"
            try:
                os.replace(exc.path, backup)
                kept = f"It has been kept as {backup}."
            except OSError as move_exc:
                kept = f"It could not be moved aside ({move_exc})."
            obj = cls(derivatives_root)
            obj.load_warning = (
                f"The study's queue file could not be read ({exc}). "
                f"{kept} A new, empty queue was started; your session JSONs "
                f"and outputs are untouched, so re-adding the recordings "
                f"restores their marks.")
            return obj
        if obj is None:
            obj = cls(derivatives_root)
        return obj

    # ── File queue management ─────────────────────────────────────────────────

    def add_file(self, path: str) -> FileEntry:
        """Add a file to the queue; silently returns existing entry if duplicate."""
        norm = os.path.normpath(path)
        key  = _path_key(norm)
        for fe in self.files:
            if _path_key(fe.path) == key:
                return fe
        fe = FileEntry(path=norm, label=os.path.basename(norm))
        self.files.append(fe)
        return fe

    # ── Exclusions ───────────────────────────────────────────────────────
    # Compared by canonical key, never by raw string. The set still stores
    # the path as it was seen, because that is what gets shown to the
    # analyst in the excluded-files dialog.

    def is_excluded(self, path: str) -> bool:
        key = _path_key(path)
        return any(_path_key(p) == key for p in self.excluded_paths)

    def exclude(self, path: str) -> None:
        if not self.is_excluded(path):
            self.excluded_paths.add(os.path.normpath(path))

    def unexclude(self, path: str) -> None:
        key = _path_key(path)
        for p in [q for q in self.excluded_paths if _path_key(q) == key]:
            self.excluded_paths.discard(p)

    def reconcile_exclusions(self) -> list:
        """Drop queued entries whose path is also excluded.

        The two lists must be disjoint: a file cannot both be in the work
        queue and have been removed from it. They drifted apart because the
        Add file(s)/Add folder actions appended without consulting the
        exclusion list, so a folder sweep silently resurrected everything
        the analyst had removed, leaving it in both.

        Exclusion wins, because it is the deliberate act. Re-adding is still
        available through the excluded-files dialog, which clears the
        exclusion properly.

        Returns the entries removed, so the caller can say how many.
        """
        ex = {_path_key(p) for p in self.excluded_paths}
        if not ex:
            return []
        dropped = [f for f in self.files if _path_key(f.path) in ex]
        if dropped:
            ids = {f.id for f in dropped}
            self.files = [f for f in self.files if f.id not in ids]
        return dropped

    def remove_file(self, file_id: str):
        self.files = [f for f in self.files if f.id != file_id]

    # ── Queue ordering ───────────────────────────────────────────────────
    # The queue is a work list, so the order is the analyst's plan for the
    # session, not an intrinsic property of the data. Moving an entry is
    # therefore a dataset edit and is persisted like any other.

    def _index_of(self, file_id: str) -> int:
        for i, f in enumerate(self.files):
            if f.id == file_id:
                return i
        return -1

    def move_up(self, file_id: str) -> bool:
        i = self._index_of(file_id)
        if i <= 0:
            return False
        self.files[i - 1], self.files[i] = self.files[i], self.files[i - 1]
        return True

    def move_down(self, file_id: str) -> bool:
        i = self._index_of(file_id)
        if i < 0 or i >= len(self.files) - 1:
            return False
        self.files[i + 1], self.files[i] = self.files[i], self.files[i + 1]
        return True

    def reset_file(self, file_id: str) -> bool:
        """Return an entry to 'not started', discarding its saved session.

        This is the destructive one. It clears the link to the saved marks
        so the next load starts from a blank inspector. The session JSON
        itself is left on disk rather than deleted, so a reset made by
        mistake is recoverable by hand; nothing in the queue points at it
        any more, which is what 'from scratch' has to mean.
        """
        fe = self.get_by_id(file_id)
        if fe is None:
            return False
        fe.status           = STATUS_NOT_STARTED
        fe.last_processed   = None
        fe.derivatives_json = None
        return True

    def get_by_id(self, file_id: str) -> Optional[FileEntry]:
        for fe in self.files:
            if fe.id == file_id:
                return fe
        return None
