"""
FIFA 11 Discord Rich Presence - minimal taskbar app (Windows)
Requires: pypresence, psutil  (tkinter ships with Python)

Opens to the taskbar. When fifa.exe (or the demo) is running, Discord shows
"Found FIFA 11!". When it closes, the presence is removed.
"""

# ---------------------------------------------------------------------------
# THEME - window look. Edit freely.
# ---------------------------------------------------------------------------
THEME = {
    "window_title":  "FIFA 11 RPC",
    "window_width":  260,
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
    "CLIENT_ID":          "1583876640205967412",  # discord.com/developers/applications
    "DETAILS":            "Found FIFA 11!",
    "LARGE_IMAGE_KEY":    "fifa11_logo",           # asset name in your Discord app (optional)
    "LARGE_IMAGE_TEXT":   "FIFA 11",
    "PROCESS_NAMES":      ["fifa.exe"],
    # Demo executable names are guesses. Check Task Manager while the demo runs
    # and add the real name here if it isn't detected.
    "DEMO_PROCESS_NAMES": ["fifa11demo.exe", "fifa11_demo.exe", "fifa11-demo.exe"],
    "CHECK_EVERY_SECONDS": 3,
}

import asyncio
import threading
import tkinter as tk

import psutil
from pypresence import Presence


def find_game():
    names = {n.lower() for n in CONFIG["PROCESS_NAMES"] + CONFIG["DEMO_PROCESS_NAMES"]}
    try:
        for p in psutil.process_iter(["name"]):
            if (p.info.get("name") or "").lower() in names:
                return True
    except Exception:
        pass
    return False


class Worker(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.stop_event = threading.Event()
        self.status = "Waiting for FIFA 11..."

    def run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        rpc = None
        shown = False

        while not self.stop_event.is_set():
            found = find_game()

            if found and rpc is None:
                try:
                    rpc = Presence(CONFIG["CLIENT_ID"], loop=loop)
                    rpc.connect()
                except Exception:
                    rpc = None
                    self.status = "Start Discord to show presence"

            if found and rpc is not None:
                try:
                    if not shown:
                        rpc.update(
                            details=CONFIG["DETAILS"],
                            large_image=CONFIG["LARGE_IMAGE_KEY"],
                            large_text=CONFIG["LARGE_IMAGE_TEXT"],
                        )
                        shown = True
                    self.status = "Found FIFA 11!"
                except Exception:
                    rpc = None
                    shown = False
                    self.status = "Start Discord to show presence"

            if not found:
                if rpc is not None:
                    try:
                        rpc.clear()
                        rpc.close()
                    except Exception:
                        pass
                    rpc = None
                shown = False
                self.status = "Waiting for FIFA 11..."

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
        self.root.title(THEME["window_title"])
        self.root.geometry(f"{THEME['window_width']}x{THEME['window_height']}")
        self.root.configure(bg=THEME["bg"])
        self.root.resizable(False, False)

        self.label = tk.Label(
            self.root, text=self.worker.status, bg=THEME["bg"], fg=THEME["text"],
            font=(THEME["font_family"], THEME["font_size"], "bold"))
        self.label.pack(expand=True)

        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.worker.start()
        self.poll()

    def poll(self):
        self.label.configure(text=self.worker.status)
        self.root.after(500, self.poll)

    def quit(self):
        self.worker.stop_event.set()
        self.worker.join(timeout=5)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App().run()
