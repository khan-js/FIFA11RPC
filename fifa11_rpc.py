"""
FIFA 11 Discord Rich Presence - system tray utility (Windows)
Requires: pypresence, psutil, pystray, pillow  (tkinter ships with Python)
"""

# ---------------------------------------------------------------------------
# THEME - every UI setting lives here. Edit freely.
# ---------------------------------------------------------------------------
THEME = {
    # Window
    "window_title":   "FIFA 11 Rich Presence",
    "window_width":   460,      # pixels
    "window_height":  0,        # 0 = fit to content automatically
    "padding":        12,       # outer window padding
    "section_pad":    10,       # padding inside each bordered section
    "gap":            8,        # vertical gap between sections

    # Colors (solid, flat)
    "bg":             "#f0f0f0",   # window background
    "surface":        "#ffffff",   # input / section background
    "border":         "#bdbdbd",   # 1px borders
    "border_focus":   "#1f1f1f",   # 1px border of focused input
    "text":           "#1a1a1a",   # primary text
    "text_muted":     "#6b6b6b",   # captions / hints
    "button_bg":      "#2b2b2b",   # primary button
    "button_fg":      "#ffffff",
    "button_hover":   "#444444",
    "button2_bg":     "#ffffff",   # secondary button
    "button2_fg":     "#1a1a1a",
    "button2_hover":  "#e6e6e6",

    # Status indicator colors
    "status_ok":      "#2e7d32",   # Connected
    "status_wait":    "#b7791f",   # Waiting for FIFA 11
    "status_off":     "#a33a3a",   # Disconnected

    # Fonts (family, size)
    "font_family":    "Segoe UI",
    "font_size":      9,
    "font_size_small": 8,
    "font_size_title": 11,

    # Tray icon (generated with Pillow when no icon.ico is found)
    "tray_icon_bg":   "#1f1f1f",
    "tray_icon_fg":   "#ffffff",
    "tray_icon_text": "11",
}

# ---------------------------------------------------------------------------
# CONFIG - default Discord settings (config.json overrides these once saved)
# ---------------------------------------------------------------------------
CONFIG = {
    "CLIENT_ID":            "1583876640205967412",  # discord.com/developers/applications
    "LARGE_IMAGE_KEY":      "fifa11_logo",                  # asset name uploaded to your Discord app
    "LARGE_IMAGE_TEXT":     "FIFA 11",
    "SMALL_IMAGE_KEY":      "ball",
    "SMALL_IMAGE_TEXT":     "Playing",
    "DETAILS":              "Exhibition Match",
    "STATE":                "FC Barcelona vs Real Madrid",

    # Process names used by Auto-detect (case-insensitive).
    # FIFA 11 full game is fifa.exe. The demo executable names below are
    # best guesses - check Task Manager while the demo runs and edit if needed.
    "PROCESS_NAMES":        ["fifa.exe"],
    "DEMO_PROCESS_NAMES":   ["fifa11demo.exe", "fifa11_demo.exe", "fifa11-demo.exe", "fifa11demo_retail.exe"],

    "ICON_FILE":            "icon.ico",   # optional, placed next to the .exe
    "CONFIG_FILE":          "config.json",
}

import asyncio
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk

import psutil
import pystray
from PIL import Image, ImageDraw, ImageFont, ImageTk
from pypresence import Presence


# ---------------------------------------------------------------------------
# Paths / settings persistence
# ---------------------------------------------------------------------------
def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


CONFIG_PATH = os.path.join(base_dir(), CONFIG["CONFIG_FILE"])

DEFAULTS = {
    "client_id":        CONFIG["CLIENT_ID"],
    "details":          CONFIG["DETAILS"],
    "state":            CONFIG["STATE"],
    "large_image":      CONFIG["LARGE_IMAGE_KEY"],
    "large_text":       CONFIG["LARGE_IMAGE_TEXT"],
    "small_image":      CONFIG["SMALL_IMAGE_KEY"],
    "small_text":       CONFIG["SMALL_IMAGE_TEXT"],
    "show_timer":       True,
    "auto_detect":      True,
    "include_demo":     True,
    "start_minimized":  False,
    "presence_enabled": True,
}


def load_settings():
    data = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            saved = json.load(f)
        for k in DEFAULTS:
            if k in saved:
                data[k] = saved[k]
    except (OSError, ValueError):
        pass
    return data


def save_settings(data):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Icon
# ---------------------------------------------------------------------------
def make_icon(size=64):
    path = os.path.join(base_dir(), CONFIG["ICON_FILE"])
    if os.path.isfile(path):
        try:
            return Image.open(path).convert("RGBA").resize((size, size))
        except Exception:
            pass
    img = Image.new("RGBA", (size, size), THEME["tray_icon_bg"])
    d = ImageDraw.Draw(img)
    font = None
    for name in ("segoeuib.ttf", "arialbd.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(name, int(size * 0.56))
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    text = THEME["tray_icon_text"]
    box = d.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text(((size - w) / 2 - box[0], (size - h) / 2 - box[1]), text,
           font=font, fill=THEME["tray_icon_fg"])
    return img


# ---------------------------------------------------------------------------
# Game detection
# ---------------------------------------------------------------------------
def find_game(include_demo):
    names = {n.lower() for n in CONFIG["PROCESS_NAMES"]}
    if include_demo:
        names |= {n.lower() for n in CONFIG["DEMO_PROCESS_NAMES"]}
    try:
        for p in psutil.process_iter(["name", "create_time"]):
            n = (p.info.get("name") or "").lower()
            if n in names:
                return n, p.info.get("create_time")
    except Exception:
        pass
    return None, None


def clean(text, limit=128):
    """Discord rejects strings shorter than 2 chars, so drop them."""
    text = (text or "").strip()
    if len(text) < 2:
        return None
    return text[:limit]


# ---------------------------------------------------------------------------
# Background RPC worker
# ---------------------------------------------------------------------------
class RPCWorker(threading.Thread):
    def __init__(self, settings, enabled):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.settings = dict(settings)
        self.enabled = enabled
        self.stop_event = threading.Event()
        self.dirty = threading.Event()
        self.status = "Disconnected"
        self.detail = ""

    def set_settings(self, settings):
        with self.lock:
            self.settings = dict(settings)
        self.dirty.set()

    def set_enabled(self, value):
        self.enabled = value
        self.dirty.set()

    def shutdown(self):
        self.stop_event.set()
        self.dirty.set()
        self.join(timeout=3)

    def run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        rpc = None
        rpc_client = None
        start_ts = None
        last_push = 0.0
        last_try = 0.0

        def close_rpc():
            nonlocal rpc, rpc_client
            if rpc is not None:
                try:
                    rpc.clear()
                except Exception:
                    pass
                try:
                    rpc.close()
                except Exception:
                    pass
            rpc = None
            rpc_client = None

        while not self.stop_event.is_set():
            with self.lock:
                s = dict(self.settings)
            enabled = self.enabled
            force = self.dirty.is_set()
            self.dirty.clear()

            if s["auto_detect"]:
                proc_name, ctime = find_game(s["include_demo"])
                running = proc_name is not None
            else:
                proc_name, ctime, running = None, None, True

            now = time.time()
            active = enabled and running

            if not active:
                close_rpc()
                if not enabled:
                    self.status, self.detail = "Disconnected", "Presence is off"
                else:
                    self.status, self.detail = "Waiting for FIFA 11", "Looking for fifa.exe"
            else:
                client_id = str(s["client_id"]).strip()
                if rpc is not None and rpc_client != client_id:
                    close_rpc()

                if rpc is None and now - last_try >= 5:
                    last_try = now
                    if not client_id.isdigit():
                        self.status, self.detail = "Disconnected", "Set a valid Client ID"
                    else:
                        try:
                            rpc = Presence(client_id, loop=loop)
                            rpc.connect()
                            rpc_client = client_id
                            start_ts = int(ctime) if ctime else int(now)
                            force = True
                        except Exception:
                            rpc = None
                            self.status, self.detail = "Disconnected", "Discord is not running"

                if rpc is not None:
                    if force or now - last_push >= 15:
                        kwargs = {
                            "details":     clean(s["details"]),
                            "state":       clean(s["state"]),
                            "large_image": clean(s["large_image"]),
                            "large_text":  clean(s["large_text"]),
                            "small_image": clean(s["small_image"]),
                            "small_text":  clean(s["small_text"]),
                            "start":       start_ts if s["show_timer"] else None,
                        }
                        kwargs = {k: v for k, v in kwargs.items() if v is not None}
                        if not kwargs:
                            kwargs = {"details": "FIFA 11"}
                        try:
                            rpc.update(**kwargs)
                            last_push = now
                            self.status = "Connected"
                            self.detail = proc_name or "Manual mode"
                        except Exception:
                            close_rpc()
                            self.status, self.detail = "Disconnected", "Lost connection to Discord"
                    elif self.status != "Connected":
                        self.status = "Connected"

            self.dirty.wait(timeout=1.5)

        close_rpc()
        try:
            loop.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------
class App:
    def __init__(self):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        self.settings = load_settings()
        self.actions = queue.Queue()
        self._debounce = None
        self._quitting = False

        self.worker = RPCWorker(self.settings, self.settings["presence_enabled"])

        self.root = tk.Tk()
        self.root.title(THEME["window_title"])
        self.root.configure(bg=THEME["bg"])
        self.root.resizable(False, False)

        self.font = (THEME["font_family"], THEME["font_size"])
        self.font_small = (THEME["font_family"], THEME["font_size_small"])
        self.font_bold = (THEME["font_family"], THEME["font_size"], "bold")
        self.font_title = (THEME["font_family"], THEME["font_size_title"], "bold")

        self.icon_image = make_icon(64)
        try:
            self._tk_icon = ImageTk.PhotoImage(self.icon_image.resize((32, 32)))
            self.root.iconphoto(True, self._tk_icon)
        except Exception:
            pass

        self.vars = {}
        self.build_ui()
        self.root.update_idletasks()
        h = THEME["window_height"] or self.root.winfo_reqheight()
        self.root.geometry(f"{THEME['window_width']}x{h}")

        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        self.root.bind("<Unmap>", self.on_unmap)

        self.setup_tray()
        self.worker.start()

        for var in self.vars.values():
            var.trace_add("write", self.on_change)

        if self.settings["start_minimized"]:
            self.root.withdraw()

        self.poll()

    # ---- widgets -----------------------------------------------------------
    def section(self, title):
        outer = tk.Frame(self.body, bg=THEME["surface"],
                         highlightthickness=1, highlightbackground=THEME["border"])
        outer.pack(fill="x", pady=(0, THEME["gap"]))
        inner = tk.Frame(outer, bg=THEME["surface"])
        inner.pack(fill="x", padx=THEME["section_pad"], pady=THEME["section_pad"])
        tk.Label(inner, text=title.upper(), bg=THEME["surface"], fg=THEME["text_muted"],
                 font=self.font_small, anchor="w").grid(row=0, column=0, columnspan=2,
                                                        sticky="w", pady=(0, 6))
        inner.columnconfigure(0, weight=1, uniform="c")
        inner.columnconfigure(1, weight=1, uniform="c")
        return inner

    def make_var(self, key):
        v = self.vars.get(key)
        if v is None:
            if isinstance(DEFAULTS[key], bool):
                v = tk.BooleanVar(value=bool(self.settings[key]))
            else:
                v = tk.StringVar(value=str(self.settings[key]))
            self.vars[key] = v
        return v

    def entry(self, parent, label, key, row, col=0, colspan=2):
        pad_r = 6 if (colspan == 1 and col == 0) else 0
        pad_l = 6 if (colspan == 1 and col == 1) else 0
        tk.Label(parent, text=label, bg=THEME["surface"], fg=THEME["text"],
                 font=self.font, anchor="w").grid(row=row, column=col, columnspan=colspan,
                                                  sticky="w", padx=(pad_l, pad_r))
        e = tk.Entry(parent, textvariable=self.make_var(key), font=self.font,
                     relief="flat", bd=0, bg=THEME["surface"], fg=THEME["text"],
                     insertbackground=THEME["text"],
                     highlightthickness=1, highlightbackground=THEME["border"],
                     highlightcolor=THEME["border_focus"])
        e.grid(row=row + 1, column=col, columnspan=colspan, sticky="ew",
               padx=(pad_l, pad_r), pady=(2, 8), ipady=4)

    def check(self, parent, text, key, row):
        tk.Checkbutton(parent, text=text, variable=self.make_var(key), font=self.font,
                       bg=THEME["surface"], fg=THEME["text"], activebackground=THEME["surface"],
                       activeforeground=THEME["text"], selectcolor=THEME["surface"],
                       bd=0, highlightthickness=0, anchor="w").grid(
            row=row, column=0, columnspan=2, sticky="w")

    def radio(self, parent, text, value, row):
        tk.Radiobutton(parent, text=text, value=value, variable=self.make_var("auto_detect"),
                       font=self.font, bg=THEME["surface"], fg=THEME["text"],
                       activebackground=THEME["surface"], activeforeground=THEME["text"],
                       selectcolor=THEME["surface"], bd=0, highlightthickness=0,
                       anchor="w").grid(row=row, column=0, columnspan=2, sticky="w")

    def button(self, parent, text, command, primary):
        bg = THEME["button_bg"] if primary else THEME["button2_bg"]
        fg = THEME["button_fg"] if primary else THEME["button2_fg"]
        hover = THEME["button_hover"] if primary else THEME["button2_hover"]
        b = tk.Button(parent, text=text, command=command, font=self.font,
                      bg=bg, fg=fg, activebackground=hover, activeforeground=fg,
                      relief="flat", bd=0, cursor="hand2",
                      highlightthickness=1,
                      highlightbackground=THEME["button_bg"] if primary else THEME["border"])
        b.bind("<Enter>", lambda e: b.configure(bg=hover))
        b.bind("<Leave>", lambda e: b.configure(bg=bg))
        return b

    def build_ui(self):
        self.body = tk.Frame(self.root, bg=THEME["bg"])
        self.body.pack(fill="both", expand=True, padx=THEME["padding"], pady=THEME["padding"])

        tk.Label(self.body, text=THEME["window_title"], bg=THEME["bg"], fg=THEME["text"],
                 font=self.font_title, anchor="w").pack(fill="x", pady=(0, THEME["gap"]))

        # Status
        st = tk.Frame(self.body, bg=THEME["surface"],
                      highlightthickness=1, highlightbackground=THEME["border"])
        st.pack(fill="x", pady=(0, THEME["gap"]))
        row = tk.Frame(st, bg=THEME["surface"])
        row.pack(fill="x", padx=THEME["section_pad"], pady=THEME["section_pad"])
        self.dot = tk.Canvas(row, width=10, height=10, bg=THEME["surface"], highlightthickness=0)
        self.dot.pack(side="left", padx=(0, 8))
        self.dot_shape = self.dot.create_rectangle(0, 0, 10, 10, fill=THEME["status_off"], width=0)
        self.status_label = tk.Label(row, text="Disconnected", bg=THEME["surface"],
                                     fg=THEME["text"], font=self.font_bold)
        self.status_label.pack(side="left")
        self.detail_label = tk.Label(row, text="", bg=THEME["surface"],
                                     fg=THEME["text_muted"], font=self.font_small)
        self.detail_label.pack(side="right")

        # Connection
        s = self.section("Connection")
        self.entry(s, "Discord Application (Client) ID", "client_id", 1)
        self.radio(s, "Auto-detect FIFA 11", True, 3)
        self.radio(s, "Manual Always On", False, 4)
        tk.Frame(s, bg=THEME["surface"], height=4).grid(row=5, column=0)
        self.check(s, "Include FIFA 11 Demo in detection", "include_demo", 6)

        # Text
        s = self.section("Presence text")
        self.entry(s, "Details", "details", 1)
        self.entry(s, "State", "state", 3)

        # Images
        s = self.section("Images")
        self.entry(s, "Large image key", "large_image", 1, col=0, colspan=1)
        self.entry(s, "Large hover text", "large_text", 1, col=1, colspan=1)
        self.entry(s, "Small image key", "small_image", 3, col=0, colspan=1)
        self.entry(s, "Small hover text", "small_text", 3, col=1, colspan=1)

        # Options
        s = self.section("Options")
        self.check(s, "Show Playtime Timer", "show_timer", 1)
        self.check(s, "Start Minimized to Tray", "start_minimized", 2)

        # Buttons
        bar = tk.Frame(self.body, bg=THEME["bg"])
        bar.pack(fill="x")
        bar.columnconfigure(0, weight=3, uniform="b")
        bar.columnconfigure(1, weight=2, uniform="b")
        self.button(bar, "Connect / Update Presence", self.connect_clicked, True).grid(
            row=0, column=0, sticky="ew", ipady=5, padx=(0, 4))
        self.button(bar, "Disconnect", self.disconnect_clicked, False).grid(
            row=0, column=1, sticky="ew", ipady=5, padx=(4, 0))

    # ---- settings ---------------------------------------------------------
    def collect(self):
        data = {k: v.get() for k, v in self.vars.items()}
        data["presence_enabled"] = self.worker.enabled
        return data

    def apply(self):
        data = self.collect()
        self.settings = data
        save_settings(data)
        self.worker.set_settings(data)

    def on_change(self, *_):
        if self._debounce is not None:
            self.root.after_cancel(self._debounce)
        self._debounce = self.root.after(500, self.apply)

    def connect_clicked(self):
        self.worker.set_enabled(True)
        self.apply()
        self.update_tray_menu()

    def disconnect_clicked(self):
        self.worker.set_enabled(False)
        self.apply()
        self.update_tray_menu()

    # ---- window / tray ----------------------------------------------------
    def setup_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem("Open Settings", lambda i, it: self.actions.put("show"), default=True),
            pystray.MenuItem("Toggle Presence (On/Off)", lambda i, it: self.actions.put("toggle"),
                             checked=lambda item: self.worker.enabled),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda i, it: self.actions.put("quit")),
        )
        self.tray = pystray.Icon("fifa11_rpc", self.icon_image, THEME["window_title"], menu)
        self.tray.run_detached()

    def update_tray_menu(self):
        try:
            self.tray.update_menu()
        except Exception:
            pass

    def on_unmap(self, event):
        if event.widget is self.root and self.root.state() == "iconic":
            self.root.after(0, self.hide)

    def hide(self):
        self.apply()
        self.root.withdraw()

    def show(self):
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(150, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def quit(self):
        if self._quitting:
            return
        self._quitting = True
        try:
            self.apply()
        except Exception:
            pass
        self.worker.shutdown()
        try:
            self.tray.stop()
        except Exception:
            pass
        self.root.destroy()

    def poll(self):
        try:
            while True:
                action = self.actions.get_nowait()
                if action == "show":
                    self.show()
                elif action == "toggle":
                    self.worker.set_enabled(not self.worker.enabled)
                    self.apply()
                    self.update_tray_menu()
                elif action == "quit":
                    self.quit()
                    return
        except queue.Empty:
            pass

        status = self.worker.status
        color = {"Connected": THEME["status_ok"],
                 "Waiting for FIFA 11": THEME["status_wait"]}.get(status, THEME["status_off"])
        self.status_label.configure(text=status)
        self.detail_label.configure(text=self.worker.detail)
        self.dot.itemconfigure(self.dot_shape, fill=color)
        self.root.after(250, self.poll)

    def run(self):
        self.root.mainloop()
        sys.exit(0)


if __name__ == "__main__":
    App().run()
