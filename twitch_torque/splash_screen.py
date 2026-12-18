"""
twitch_torque.splash_screen
~~~~~~~~~~~~~~~~~~~~~~~~~~~
Splash screen shown while the main application and heavy dependencies load.
"""

import tkinter as tk
from tkinter import ttk


class SplashScreen:
    def __init__(self):
        self.root = tk.Tk()
        self.root.overrideredirect(True)   # no title bar / border

        # ── Dimensions & position ─────────────────────────────────────────────
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        w, h = 460, 240
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.root.geometry(f'{w}x{h}+{x}+{y}')
        self.root.configure(bg='#1C2833')

        # ── Window icon ────────────────────────────────────────────────────────
        try:
            import pathlib, sys
            _base = (pathlib.Path(sys._MEIPASS) if getattr(sys, 'frozen', False)
                     else pathlib.Path(__file__).parent)
            _ico = _base / 'ITT.ico'
            if _ico.exists():
                self.root.iconbitmap(str(_ico))
        except Exception:
            pass

        # ── Thin accent border ────────────────────────────────────────────────
        border = tk.Frame(self.root, bg='#2E86C1', bd=0)
        border.place(x=0, y=0, width=w, height=4)

        # ── Main content frame ────────────────────────────────────────────────
        frame = tk.Frame(self.root, bg='#1C2833')
        frame.pack(expand=True, fill='both', padx=28, pady=18)

        # Tool name
        tk.Label(
            frame,
            text="Twitch Torque Analyser",
            font=('Helvetica', 20, 'bold'),
            fg='#FDFEFE',
            bg='#1C2833',
        ).pack(pady=(8, 2))

        # Subtitle
        tk.Label(
            frame,
            text="Spike2 twitch-torque inspection & metric extraction",
            font=('Helvetica', 10),
            fg='#85C1E9',
            bg='#1C2833',
        ).pack(pady=(0, 14))

        # Loading message (updated dynamically)
        self.message = tk.Label(
            frame,
            text="Initialising…",
            font=('Helvetica', 10),
            fg='#AEB6BF',
            bg='#1C2833',
        )
        self.message.pack(pady=(0, 10))

        # Progress bar
        style = ttk.Style()
        style.theme_use('default')
        style.configure(
            "Splash.Horizontal.TProgressbar",
            thickness=10,
            troughcolor='#2C3E50',
            background='#2E86C1',
        )
        self.progress = ttk.Progressbar(
            frame,
            style="Splash.Horizontal.TProgressbar",
            length=360,
            mode='indeterminate',
        )
        self.progress.pack(pady=(0, 12))
        self.progress.start(8)

        # Bottom row: version left, author right
        try:
            from .version import TOOL_VERSION
        except ImportError:          # run directly, not as part of the package
            from version import TOOL_VERSION
        bottom = tk.Frame(frame, bg='#1C2833')
        bottom.pack(fill='x', side='bottom')
        tk.Label(
            bottom,
            text=f"v{TOOL_VERSION}",
            font=('Helvetica', 8),
            fg='#566573',
            bg='#1C2833',
        ).pack(side='left')
        tk.Label(
            bottom,
            text="Author: Justin Andrushko, PhD",
            font=('Helvetica', 8),
            fg='#566573',
            bg='#1C2833',
        ).pack(side='right')

        self.root.update()

    # ── Public API ────────────────────────────────────────────────────────────

    def update_message(self, message: str):
        """Update the status line while loading."""
        self.message.config(text=message)
        self.root.update()

    def close(self):
        """Dismiss the splash screen."""
        self.progress.stop()
        self.root.destroy()


def show_splash() -> SplashScreen:
    """Create and display the splash screen; returns the instance."""
    return SplashScreen()


if __name__ == "__main__":
    import time
    splash = show_splash()
    for msg in ["Loading dependencies…", "Building interface…", "Ready."]:
        time.sleep(1)
        splash.update_message(msg)
    time.sleep(0.5)
    splash.close()
