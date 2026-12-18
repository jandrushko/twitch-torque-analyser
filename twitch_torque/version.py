"""
twitch_torque.version
~~~~~~~~~~~~~~~~~~~~~
The version number, in one place.

It was previously written out by hand in app.py, in splash_screen.py and in
the PyInstaller spec, and they had already drifted: the splash said v1.0.3
while the application title said v1.0.4.

Deliberately dependency-free so the splash screen can import it without
pulling in numpy, pandas or matplotlib, which is the whole reason the
splash exists.
"""

TOOL_VERSION = "1.2.0"
