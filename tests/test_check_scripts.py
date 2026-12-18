"""
The older check scripts in tests/scripts, run under pytest.

Each runs in its own process (several create and destroy a Tk root, which
Tcl on Windows does not survive repeatedly in one process) and exits 1 if
any of its checks failed.
"""
import os
import subprocess
import sys

import pytest

HERE = os.path.join(os.path.dirname(__file__), 'scripts')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = sorted(f for f in os.listdir(HERE) if f.startswith('check_') and f.endswith('.py'))


@pytest.mark.parametrize('name', SCRIPTS)
def test_check_script(name):
    env = dict(os.environ, PYTHONPATH=ROOT + os.pathsep + os.environ.get('PYTHONPATH', ''),
               PYTHONIOENCODING='utf-8')
    r = subprocess.run([sys.executable, os.path.join(HERE, name)], cwd=ROOT, env=env,
                       capture_output=True, text=True, encoding='utf-8', timeout=600)
    assert r.returncode == 0, f'{name} exit {r.returncode}\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}'


def test_build_spec_lists_every_module():
    """A module left out of twitch_torque.spec is missing from the
    packaged app and only fails there, at run time."""
    import re
    spec = set(re.findall(r"'twitch_torque\.(\w+)'",
                          open(os.path.join(ROOT, 'twitch_torque.spec'), encoding='utf-8').read()))
    pkg = {f[:-3] for f in os.listdir(os.path.join(ROOT, 'twitch_torque')) if f.endswith('.py')} - {'__init__', '__main__'}
    assert pkg - spec == set() and spec - pkg == set()
