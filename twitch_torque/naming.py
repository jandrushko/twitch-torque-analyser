"""
twitch_torque.naming
~~~~~~~~~~~~~~~~~~~~
Where outputs go and what they are called, in one place.

These recordings carry MEP data as well as twitch torque, and more than one
tool writes into the same derivatives tree. So outputs:

  * live in a 'beh' folder inside the session folder, keeping this tool's
    results together and out of the way of any other analysis;
  * lead with the RECORDING's name, so a folder sorts by recording rather
    than by which tool produced it;
  * carry the tool tag before the role suffix.

    derivatives/sub-002/ses-3/beh/
        sub-002_ses-3_limb-right_250509_twitch_torque_trials.csv
        sub-002_ses-3_limb-right_250509_twitch_torque_session.json
        figures/

Five places needed to agree about this: the exporter, Stage 2's scan, the
results summary, session discovery, and the app's session save. They were
already coupled by a literal string prefix, and Stage 2 required it, so
renaming without one shared module would have silently stopped group
analysis finding anything.

Legacy 'twitch_torque_<stem>_...' names are still RECOGNISED, so existing
work is not orphaned, but new files are written the new way.
"""

from __future__ import annotations
import os

#: Identifies this tool's outputs among other analyses of the same recording.
TOOL_TAG = "twitch_torque"

#: Sub-folder within the session folder. 'beh' for behavioural.
OUTPUT_SUBDIR = "beh"

_TRIALS = f"_{TOOL_TAG}_trials.csv"
_SESSION = f"_{TOOL_TAG}_session.json"
_LEGACY_PREFIX = f"{TOOL_TAG}_"


def derivatives_base(derivatives_root: str) -> str:
    """The top-level derivatives folder, above any sub-XXX/ses-YYY."""
    base = derivatives_root or ""
    if os.path.basename(os.path.normpath(base)).lower() != "derivatives":
        base = os.path.join(base, "derivatives")
    return base


def output_dir(derivatives_root: str, sub_label: str = "",
               create: bool = True) -> str:
    """derivatives/<sub_label>/beh, created if asked.

    *sub_label* is "sub-XXX/ses-YYY" with either separator: a session saved
    on Windows stores "sub-XXX\\ses-YYY", which elsewhere (macOS, Linux, the
    browser) used to name ONE folder, so an update wrote a second copy of
    the outputs into "derivatives/sub-XXX\\ses-YYY/beh" beside the originals.
    """
    base = derivatives_base(derivatives_root)
    parts = [p for p in str(sub_label or "").replace("\\", "/").split("/") if p]
    d = os.path.join(base, *parts, OUTPUT_SUBDIR)
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def stem_of(input_file: str) -> str:
    return os.path.splitext(os.path.basename(input_file or ""))[0]


def base_name(input_file: str) -> str:
    """'<recording>_twitch_torque', the stem every output shares."""
    return f"{stem_of(input_file)}_{TOOL_TAG}"


def trials_csv(input_file: str) -> str:
    return f"{base_name(input_file)}_trials.csv"


def session_json(input_file: str) -> str:
    return f"{base_name(input_file)}_session.json"


def is_trials_csv(filename: str) -> bool:
    """New layout, or the legacy prefixed name."""
    fn = os.path.basename(filename or "")
    return fn.endswith(_TRIALS) or (
        fn.startswith(_LEGACY_PREFIX) and fn.endswith("_trials.csv"))


def is_session_json(filename: str) -> bool:
    fn = os.path.basename(filename or "")
    return fn.endswith(_SESSION) or (
        fn.startswith(_LEGACY_PREFIX) and fn.endswith("_session.json"))
