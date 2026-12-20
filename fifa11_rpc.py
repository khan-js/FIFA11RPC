"""
FIFA Discord Rich Presence - minimal taskbar app (Windows)
Requires: pypresence, psutil  (tkinter ships with Python)

Runs as a taskbar-only app (no visible window; the status is the taskbar button's title). When a supported FIFA game is running, Discord shows
"Found <game>!". Games that Discord already supports show a status message
instead, and no presence is set for them.
"""

# ---------------------------------------------------------------------------
# THEME - window look. Edit freely.
# ---------------------------------------------------------------------------
THEME = {
    "window_title":  "FIFA RPC",
    "window_width":  300,
    "window_height": 70,
    "bg":            "#f0f0f0",
    "text":          "#1a1a1a",
    "font_family":   "Segoe UI",
    "font_size":     10,
}

# ---------------------------------------------------------------------------
# CONFIG - Discord and detection settings
# ---------------------------------------------------------------------------
CONFIG = {
    "CLIENT_ID":           "1583876640205967412",  # discord.com/developers/applications
    "CHECK_EVERY_SECONDS": 3,
}

# ---------------------------------------------------------------------------
# GAMES - checked in order, first match wins.
#   "exes":    process names (lowercase). Best guesses for the older titles:
#              confirm them in Task Manager while each game runs and edit here.
#   "discord": True = Discord already supports this game, so only show a status.
# ---------------------------------------------------------------------------
GAMES = [
    # Discord-supported titles (status only, no presence set)
    *[{"name": f"FIFA {y}", "exes": [f"fifa{y % 100:02d}.exe"], "discord": True}
      for y in range(2014, 2024)],
    *[{"name": f"FC {y}", "exes": [f"fc{y % 100:02d}.exe"], "discord": True}
      for y in range(2024, 2028)],

    # Presence-supported titles
    {"name": "FIFA 11", "image": "fifa11_logo",
     "exes": ["fifa.exe", "fifa11demo.exe", "fifa11_demo.exe", "fifa11-demo.exe"]},
    {"name": "FIFA 12", "exes": ["fifa12.exe"]},
    {"name": "FIFA 10", "exes": ["fifa10.exe"]},
    {"name": "FIFA 09", "exes": ["fifa09.exe"]},
    {"name": "FIFA 08", "exes": ["fifa08.exe"]},
    {"name": "FIFA 07", "exes": ["fifa07.exe"]},
    {"name": "FIFA 06", "exes": ["fifa06.exe"]},
    {"name": "FIFA Football 2005", "exes": ["fifa2005.exe"]},
    {"name": "FIFA Football 2004", "exes": ["fifa2004.exe"]},
    {"name": "FIFA Football 2003", "exes": ["fifa2003.exe"]},
    {"name": "FIFA Football 2002", "exes": ["fifa2002.exe"]},
    {"name": "FIFA 2001", "exes": ["fifa2001.exe"]},
    {"name": "FIFA 2000", "exes": ["fifa2000.exe"]},
    {"name": "FIFA 99", "exes": ["fifa99.exe"]},
    {"name": "FIFA: Road to World Cup 98", "exes": ["fifa98.exe", "rtwc98.exe"]},
    {"name": "FIFA 97", "exes": ["fifa97.exe"]},
    {"name": "FIFA Soccer 96", "exes": ["fifa96.exe"]},
    {"name": "FIFA International Soccer", "exes": ["fifa93.exe", "fifaint.exe"]},
]

import asyncio
import re
import threading
import tkinter as tk

import psutil
from pypresence import Presence


# Each game's Discord large image key: set "image" explicitly, or it is derived
# from the name (e.g. "FIFA 97" -> "fifa_97"). Upload assets with these names.
for _g in GAMES:
    if "image" not in _g:
        _g["image"] = re.sub(r"[^a-z0-9]+", "_", _g["name"].lower()).strip("_")

# Only FIFA 11 (and its demo) is active for now. Every other presence title
# shows "Coming soon" instead of setting a presence.
for _g in GAMES:
    if not _g.get("discord") and _g["name"] != "FIFA 11":
        _g["coming_soon"] = True


def running_exes():
    try:
        return {(p.info.get("name") or "").lower()
                for p in psutil.process_iter(["name"])}
    except Exception:
        return set()


def detect_game():
    running = running_exes()
    for game in GAMES:
        if running.intersection(game["exes"]):
            return game
    return None


class Worker(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.stop_event = threading.Event()
        self.status = "Waiting for FIFA..."

    def run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        rpc = None
        shown_name = None

        while not self.stop_event.is_set():
            game = detect_game()

            if game is None or game.get("discord") or game.get("coming_soon"):
                # Nothing to show, or Discord handles this game itself
                if rpc is not None:
                    try:
                        rpc.clear()
                        rpc.close()
                    except Exception:
                        pass
                    rpc = None
                shown_name = None
                if game is None:
                    self.status = "Waiting for FIFA..."
                elif game.get("coming_soon"):
                    self.status = "Coming soon"
                else:
                    self.status = f"Supported By Discord, Open {game['name']}"
            else:
                if rpc is None:
                    try:
                        rpc = Presence(CONFIG["CLIENT_ID"], loop=loop)
                        rpc.connect()
                    except Exception:
                        rpc = None
                        shown_name = None
                if rpc is not None:
                    try:
                        if shown_name != game["name"]:
                            rpc.update(
                                details=f"Found {game['name']}!",
                                large_image=game["image"],
                                large_text=game["name"],
                            )
                            shown_name = game["name"]
                        self.status = f"Found {game['name']}!"
                    except Exception:
                        rpc = None
                        shown_name = None
                        self.status = "Start Discord to show presence"
                else:
                    self.status = "Start Discord to show presence"

            self.stop_event.wait(CONFIG["CHECK_EVERY_SECONDS"])

        if rpc is not None:
            try:
                rpc.clear()
                rpc.close()
            except Exception:
                pass
        loop.close()


class App:
    def __init__(self):
        self.worker = Worker()

        self.root = tk.Tk()
        # No visible window: 1x1 pixel, fully transparent, iconified at launch.
        # The taskbar button shows only a fixed title, no status.
        self.root.geometry("1x1+0+0")
        self.root.attributes("-alpha", 0.0)
        self.root.title(THEME["window_title"])
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        self.worker.start()
        self.root.update()
        self.root.iconify()
        self.poll()

    def poll(self):
        self.root.after(500, self.poll)

    def quit(self):
        self.worker.stop_event.set()
        self.worker.join(timeout=5)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App().run()
